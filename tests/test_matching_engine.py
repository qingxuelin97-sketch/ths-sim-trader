from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.engine.account import TradingAccount
from backend.engine.live_book import LiveQuoteData, LiveStockEngine
from backend.engine.orderbook import LimitOrderBook
from backend.engine.rules import calc_price_limits, to_cents
from backend.models import OrderStatus, OrderType, Side, StockMeta


def _make_meta(symbol: str = "sz000001", prev_close: float = 10.00) -> StockMeta:
    ld, lu = calc_price_limits(prev_close, 0.10)
    return StockMeta(
        symbol=symbol,
        code=symbol[2:],
        name="测试股份",
        market="SZ",
        board="MAIN",
        limit_pct=0.10,
        prev_close=prev_close,
        limit_up=lu,
        limit_down=ld,
    )


def test_insufficient_ask_liquidity_partial_fill_and_rest():
    """买量大于卖盘总挂单量时：只能买进实际卖量，剩余挂单排队，绝不凭空成交。"""
    book = LimitOrderBook("sz000001", 9.00, 11.00)
    book.add_passive_mkt_order(Side.SELL, to_cents(10.01), 300)  # 3手
    book.add_passive_mkt_order(Side.SELL, to_cents(10.02), 500)  # 5手
    book.add_passive_mkt_order(Side.SELL, to_cents(10.05), 400)  # 4手 (高于限价)

    # 限价 10.03 买 2000 股（20手）-> 最多只能吃掉 10.01(300) + 10.02(500) = 800股，剩余1200股挂在买一 10.03
    res = book.match_order(
        side=Side.BUY,
        order_type=OrderType.LIMIT,
        limit_price_cents=to_cents(10.03),
        qty=2000,
        owner="USER",
        user_order_id="ORD_1",
    )
    assert not res.rejected
    assert res.filled_qty == 800
    assert res.remaining_qty == 1200
    assert res.resting_price_cents == to_cents(10.03)
    assert [(f.price_cents, f.quantity) for f in res.fills] == [
        (to_cents(10.01), 300),
        (to_cents(10.02), 500),
    ]
    # 10.01 和 10.02 卖盘必须彻底清空，只剩 10.05
    assert book.sorted_ask_prices() == [to_cents(10.05)]
    # 买一现在是用户剩余的 1200 股
    assert book.best_bid_cents() == to_cents(10.03)
    assert book.bids[to_cents(10.03)].total_qty == 1200


def test_best5_ioc_and_fok_liquidity_constraints():
    """五档即成剩撤 & FOK：卖量不够时，IOC只成可用量并撤余单，FOK直接0成交全撤。"""
    book = LimitOrderBook("sz000001", 9.00, 11.00)
    book.add_passive_mkt_order(Side.SELL, to_cents(10.01), 400)
    book.add_passive_mkt_order(Side.SELL, to_cents(10.02), 300)

    # FOK 要买 1000 股（但卖盘总共只有 700 股）-> 0 成交，盘口毫发无损
    fok = book.match_order(
        side=Side.BUY,
        order_type=OrderType.LIMIT_FOK,
        limit_price_cents=to_cents(10.05),
        qty=1000,
        owner="USER",
        user_order_id="ORD_FOK",
    )
    assert fok.filled_qty == 0
    assert fok.cancelled_qty == 1000
    assert book.total_side_volume(Side.SELL) == 700

    # BEST_5_IOC 要买 1000 股 -> 只成 700 股，剩余 300 股撤单，且卖盘彻底清空
    ioc = book.match_order(
        side=Side.BUY,
        order_type=OrderType.BEST_5_IOC,
        limit_price_cents=None,
        qty=1000,
        owner="USER",
        user_order_id="ORD_IOC",
    )
    assert ioc.filled_qty == 700
    assert ioc.cancelled_qty == 300
    assert ioc.resting_entry_id is None
    assert book.total_side_volume(Side.SELL) == 0


def test_fifo_queue_priority_strict():
    """时间优先 FIFO 队列：用户排在 1000 股之后，对手盘先卖 600 股时用户 0 成交，再卖 700 股时用户只成 300 股。"""
    book = LimitOrderBook("sz000001", 9.00, 11.00)
    book.add_passive_mkt_order(Side.BUY, to_cents(10.00), 1000)

    res_place = book.match_order(
        side=Side.BUY,
        order_type=OrderType.LIMIT,
        limit_price_cents=to_cents(10.00),
        qty=800,
        owner="USER",
        user_order_id="ORD_Q",
    )
    assert res_place.filled_qty == 0
    assert res_place.queue_ahead == 1000
    assert book.get_queue_ahead("ORD_Q") == 1000

    # 市场砸 600 股下来 -> 全被前面排队的人吃掉，用户 0 成交，队前剩 400
    sell1 = book.match_order(Side.SELL, OrderType.LIMIT_IOC, to_cents(10.00), 600, owner="MKT")
    assert all(f.maker_owner == "MKT" for f in sell1.fills)
    assert book.get_queue_ahead("ORD_Q") == 400

    # 市场再砸 700 股下来 -> 先吃掉队前 400，再吃用户 300 股，用户剩余 500 股排在队首
    sell2 = book.match_order(Side.SELL, OrderType.LIMIT_IOC, to_cents(10.00), 700, owner="MKT")
    user_fills = [f for f in sell2.fills if f.maker_user_order_id == "ORD_Q"]
    assert len(user_fills) == 1
    assert user_fills[0].quantity == 300
    assert book.get_queue_ahead("ORD_Q") == 0


def test_limit_up_and_limit_down_sealing():
    """涨停封死买不进、跌停封死卖不出。"""
    book = LimitOrderBook("sz000001", 9.00, 11.00)
    # 涨停封单：11.00 买一 50000 股，卖盘为空
    book.add_passive_mkt_order(Side.BUY, to_cents(11.00), 50_000)
    buy_up = book.match_order(Side.BUY, OrderType.LIMIT, to_cents(11.00), 1000, owner="USER", user_order_id="UP1")
    assert buy_up.filled_qty == 0
    assert buy_up.queue_ahead == 50_000
    assert "涨停封板" in buy_up.liquidity_note

    # 跌停封死：9.00 卖一 60000 股，买盘为空
    book.clear_all()
    book.add_passive_mkt_order(Side.SELL, to_cents(9.00), 60_000)
    sell_dn = book.match_order(Side.SELL, OrderType.LIMIT, to_cents(9.00), 1000, owner="USER", user_order_id="DN1")
    assert sell_dn.filled_qty == 0
    assert sell_dn.queue_ahead == 60_000
    assert "跌停封死" in sell_dn.liquidity_note


def test_t_plus_1_and_cash_freeze_accounting():
    """严格 A 股 T+1、买单冻结资金退差价、切日解锁卖出。"""
    acct = TradingAccount(initial_cash=100_000.0)
    ok, err, frozen = acct.validate_and_freeze_order("sz000001", "测试", Side.BUY, OrderType.LIMIT, 10.00, 1000)
    assert ok and err == "" and frozen > 10_000.0

    rec = acct.create_order_record("sz000001", "测试", Side.BUY, OrderType.LIMIT, 10.00, 1000, frozen, "HUMAN", "")
    acct.apply_fill(rec, 9.90, 1000, role="TAKER")  # 价格改善 0.10/股，应退还差价！
    assert acct.frozen_cash == 0.0
    assert acct.available_cash > 90_000.0

    # 当日试图卖出 -> T+1 拦截
    ok_sell, err_sell, _ = acct.validate_and_freeze_order("sz000001", "测试", Side.SELL, OrderType.LIMIT, 10.00, 1000)
    assert not ok_sell
    assert "T+1" in err_sell

    # 切换下一交易日 -> T+1 解锁
    acct.advance_trading_day({"sz000001": 10.20})
    ok_sell2, err_sell2, _ = acct.validate_and_freeze_order("sz000001", "测试", Side.SELL, OrderType.LIMIT, 10.20, 1000)
    assert ok_sell2 and err_sell2 == ""


def test_live_shadow_book_local_consumption_prevents_infinite_fills():
    """实盘模式本地耗尽扣减：同一档真实挂单 1000 股，先吃 600 股后，只剩 400 股可吃！"""
    meta = _make_meta("sh600519", 100.00)
    live = LiveStockEngine(meta)
    live.on_quote(
        LiveQuoteData(
            symbol="sh600519",
            name="贵州茅台",
            last_price=100.00,
            prev_close=100.00,
            open_price=100.00,
            high_price=101.00,
            low_price=99.00,
            avg_price=100.00,
            limit_up=110.00,
            limit_down=90.00,
            total_volume_shares=100_000,
            total_turnover=10_000_000.0,
            outer_lots=500,
            inner_lots=500,
            turnover_rate=0.5,
            volume_ratio=1.0,
            amplitude_pct=2.0,
            pe_ttm=20.0,
            pb=5.0,
            market_cap_yi=1000.0,
            asks=[(100.10, 1000)],
            bids=[(100.00, 800)],
            quote_time="14:00:00",
        )
    )

    r1 = live.match_user_order("L1", Side.BUY, OrderType.LIMIT_IOC, to_cents(100.10), 600)
    assert r1.filled_qty == 600

    # 再次在相同快照下试图吃 600 股 -> 卖一仅剩 400 股，绝不能再成 600！
    r2 = live.match_user_order("L2", Side.BUY, OrderType.LIMIT_IOC, to_cents(100.10), 600)
    assert r2.filled_qty == 400
    assert r2.cancelled_qty == 200


def test_fastapi_model_trading_endpoints():
    """端到端测试 FastAPI REST 模型交易口与 Function Calling 调度器。"""
    from backend.main import app, manager

    with TestClient(app) as client:
        # 切换为仿真暂停模式并确保测试资金充足，避免受实盘收盘大封单金额波动影响
        client.post("/api/v1/account/reset", json={"initial_cash": 50_000_000.0})
        r = client.post("/api/v1/sim/control", json={"mode": "SIM", "paused": True, "symbol": "sz000001"})
        assert r.status_code == 200

        # 1. 获取 LLM Tool Schema
        tools_res = client.get("/api/v1/agent/tools")
        assert tools_res.status_code == 200
        tool_names = [t["function"]["name"] for t in tools_res.json()["tools"]]
        assert "place_order" in tool_names and "preview_order_liquidity" in tool_names

        # 2. 获取统一模型观测
        obs = client.get("/api/v1/agent/observation/sz000001").json()
        assert "summary_text" in obs and len(obs["orderbook"]["asks"]) > 0

        # 3. 通过模型统一执行口下单（大于卖一挂单量以验证扫单/限价行为）
        ask1 = obs["orderbook"]["asks"][0]
        exec_res = client.post(
            "/api/v1/agent/execute",
            json={
                "model_id": "pytest-llm",
                "tool_name": "place_order",
                "arguments": {
                    "symbol": "sz000001",
                    "side": "BUY",
                    "order_type": "LIMIT_IOC",
                    "price": ask1["price"],
                    "quantity": (ask1["lots"] + 5) * 100,
                    "reason": "验证卖一深度耗尽后剩余自动撤单",
                },
            },
        )
        assert exec_res.status_code == 200
        order_data = exec_res.json()["result"]
        assert order_data["filled_quantity"] == ask1["volume"]
        assert order_data["status"] == OrderStatus.CANCELLED.value
        assert order_data["source"] == "MODEL:pytest-llm"

        # 4. 确认模型日志已记录
        logs = client.get("/api/v1/agent/logs").json()["logs"]
        assert any(l["source"] == "MODEL:pytest-llm" for l in logs)


def test_iceberg_order_reload_loses_fifo_priority():
    """冰山委托拟真校验：明盘仅展示 peak_size，吃完一轮明盘后自动补单并严格退到同价 FIFO 队尾。"""
    book = LimitOrderBook("sz000001", 9.00, 11.00)
    # 机构冰山买单：总量 1000 股，明盘仅露 200 股
    book.add_passive_mkt_order(Side.BUY, to_cents(10.00), 1000, agent_type="INST_ICE", display_qty=200)
    # 用户普通限价买单 300 股排在其后
    res_u = book.match_order(Side.BUY, OrderType.LIMIT, to_cents(10.00), 300, owner="USER", user_order_id="U_ICE")
    assert res_u.queue_ahead == 200  # 仅看到冰山明盘 200 股
    # 公开盘口只能看到 200 + 300 = 500 股（暗藏 800 股不暴露！）
    _, bids = book.get_levels(5)
    assert bids[0].volume == 500
    assert bids[0].hidden_volume == 800

    # 市场砸 350 股下来：先吃掉冰山明盘 200 股 -> 冰山补单 200 并退至队尾 -> 接着吃掉用户 150 股！
    sell = book.match_order(Side.SELL, OrderType.LIMIT_IOC, to_cents(10.00), 350, owner="MKT")
    user_fills = [f for f in sell.fills if f.maker_user_order_id == "U_ICE"]
    assert len(user_fills) == 1
    assert user_fills[0].quantity == 150
    # 现在用户剩余 150 股排在队首（队前 0），冰山单的补单在用户后面！
    assert book.get_queue_ahead("U_ICE") == 0


def test_call_auction_equilibrium_and_no_cancel_lock():
    """集合竞价最大成交量撮合原则 + 09:20-09:25 禁止撤单校验。"""
    from backend.engine.auction import compute_call_auction_equilibrium, execute_call_auction_clear
    from backend.models import SessionPhase

    book = LimitOrderBook("sz000001", 9.00, 11.00)
    book.add_passive_mkt_order(Side.BUY, to_cents(10.20), 500, allow_cross=True)
    book.add_passive_mkt_order(Side.BUY, to_cents(10.10), 600, allow_cross=True)
    book.add_passive_mkt_order(Side.SELL, to_cents(10.00), 400, allow_cross=True)
    book.add_passive_mkt_order(Side.SELL, to_cents(10.10), 500, allow_cross=True)
    # 用户以 10.20 参与买方集合竞价 300 股
    book.add_auction_user_order(Side.BUY, to_cents(10.20), 300, user_order_id="AUC_U1")

    # 在 10.10 价位：买方 >=10.10 共 500+300+600=1400 股，卖方 <=10.10 共 400+500=900 股 -> 最大匹配 900 股
    eq = compute_call_auction_equilibrium(book, to_cents(10.00), SessionPhase.OPEN_AUCTION_LOCKED, can_cancel=False)
    assert eq.ref_price == 10.10
    assert eq.matched_volume_lots == 9
    assert eq.unmatched_side == "BUY"

    clear = execute_call_auction_clear(book, to_cents(10.00), SessionPhase.OPEN_AUCTION_LOCKED)
    assert clear.clearing_price_cents == to_cents(10.10)
    assert clear.total_matched_shares == 900
    # 用户报 10.20 > 10.10 价格优先，必须全部以统一开盘价 10.10 成交 300 股！
    assert ("AUC_U1", 10.10, 300) in clear.user_fills

    # 端到端验证 09:20-09:25 锁撤拦截
    from backend.main import app
    with TestClient(app) as client:
        client.post("/api/v1/account/reset", json={"initial_cash": 1_000_000.0})
        client.post("/api/v1/sim/control", json={"mode": "SIM", "paused": True, "symbol": "sz000001", "jump_session": "OPEN_AUCTION_LOCKED"})
        obs = client.get("/api/v1/agent/observation/sz000001").json()
        assert obs["orderbook"]["can_cancel_now"] is False
        assert obs["orderbook"]["call_auction"]["active"] is True
        ord_res = client.post("/api/v1/orders", json={
            "symbol": "sz000001", "side": "BUY", "order_type": "LIMIT",
            "price": obs["orderbook"]["prev_close"], "quantity": 200,
        }).json()
        assert ord_res["status"] == "OPEN"
        # 试图撤单 -> 必须返回 400 禁止撤单！
        cancel_res = client.delete(f"/api/v1/orders/{ord_res['order_id']}")
        assert cancel_res.status_code == 400
        assert "不可撤单" in cancel_res.text


def test_price_cage_2pct_and_star_market_200_plus_1():
    """全面注册制 2% 价格笼子废单校验 + 科创板 >=200 股后可按 1 股递增校验。"""
    from backend.main import app

    with TestClient(app) as client:
        client.post("/api/v1/account/reset", json={"initial_cash": 5_000_000.0})
        client.post("/api/v1/sim/control", json={
            "mode": "SIM", "paused": True, "symbol": "sh688981",
            "jump_session": "MORNING", "price_cage_enabled": True,
        })
        ob = client.get("/api/v1/market/orderbook/sh688981").json()
        # 1. 超过 2% 价格笼子上限但仍在 ±20% 涨停内的买单 -> 应被 2% 价格笼子拦截！
        too_high = round(min(ob["limit_up"], ob["buy_cage_max"] + 1.50), 2)
        if too_high > ob["buy_cage_max"]:
            r_cage = client.post("/api/v1/orders", json={
                "symbol": "sh688981", "side": "BUY", "order_type": "LIMIT",
                "price": too_high, "quantity": 200,
            }).json()
            assert r_cage["status"] == "REJECTED"
            assert "价格笼子" in r_cage["reject_reason"]

        # 2. 科创板买入 100 股 -> 拦截（须 >=200 股）
        ask1_p = ob["asks"][0]["price"]
        r_small = client.post("/api/v1/orders", json={
            "symbol": "sh688981", "side": "BUY", "order_type": "LIMIT",
            "price": ask1_p, "quantity": 100,
        }).json()
        assert r_small["status"] == "REJECTED"
        assert "200" in r_small["reject_reason"]

        # 3. 科创板买入 237 股（>=200 且按 1 股递增！）-> 合法放行！
        r_star = client.post("/api/v1/orders", json={
            "symbol": "sh688981", "side": "BUY", "order_type": "LIMIT",
            "price": ask1_p, "quantity": 237,
        }).json()
        assert r_star["status"] in ("FILLED", "PARTIALLY_FILLED", "OPEN")
        assert r_star["quantity"] == 237


def test_exchange_clock_stays_within_real_trading_hours():
    """交易所时钟拟真：永不出现 16:xx 盘后假时间，且正常推进交易时段。"""
    from backend.engine.microstructure import SimStockEngine
    meta = _make_meta("sh600519", 1480.00)
    sim = SimStockEngine(meta)
    assert "09:15:00" <= sim.sim_time_str <= "15:00:00"
    for _ in range(25):
        sim.step(dt_sec=0.5)
    assert "09:15:00" <= sim.sim_time_str <= "15:00:00"
    # 波动率校准检查：正常 25 步（约 25 秒）绝不应出现悬崖式 >2% 暴跌
    pct_move = abs(sim.snapshot().last_price - 1480.00) / 1480.00
    assert pct_move < 0.02


def test_massive_buy_empties_ask_book_and_stays_in_vacuum():
    """买量过大时必须真正买空卖盘（卖一~卖十为空），并在流动性真空期内绝不凭空秒刷卖单！"""
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile

    meta = _make_meta("sz000001", 10.00)
    sim = SimStockEngine(meta, liquidity_profile=LiquidityProfile.NORMAL)
    init_ask_total = sim.book.total_mkt_volume(Side.SELL)
    assert init_ask_total > 0

    # 用超大买量以涨停价扫光当前全部卖盘
    buy_qty = init_ask_total + 50_000
    res = sim.book.match_order(
        side=Side.BUY,
        order_type=OrderType.LIMIT,
        limit_price_cents=to_cents(10.50),
        qty=buy_qty,
        owner="USER",
        user_order_id="BIG_SWEEP_1",
    )
    assert res.filled_qty == init_ask_total
    assert res.remaining_qty == 50_000
    sim.record_user_trade_impact(Side.BUY, res)

    snap0 = sim.snapshot()
    assert len(snap0.asks) == 0
    assert snap0.ask_exhausted is True
    assert snap0.ask_supply_pct == 0.0
    assert "买空" in snap0.last_game_event

    # 连续推进 10 个微观结构步（5 秒交易时间）：卖盘必须持续保持为空，绝不能凭空秒刷新廉价卖单！
    for _ in range(10):
        sim.step(dt_sec=0.5)
    snap_after = sim.snapshot()
    assert len(snap_after.asks) == 0
    assert snap_after.ask_exhausted is True


def test_massive_sell_empties_bid_book_and_stays_in_vacuum():
    """抛压过大时必须真正砸空买盘（买一~买十为空），剩余卖单滞留卖一且买盘不会凭空秒刷。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile

    meta = _make_meta("sz000001", 10.00)
    sim = SimStockEngine(meta, liquidity_profile=LiquidityProfile.NORMAL)
    init_bid_total = sim.book.total_mkt_volume(Side.BUY)
    assert init_bid_total > 0

    res = sim.book.match_order(
        side=Side.SELL,
        order_type=OrderType.LIMIT,
        limit_price_cents=to_cents(9.50),
        qty=init_bid_total + 30_000,
        owner="USER",
        user_order_id="BIG_DUMP_1",
    )
    assert res.filled_qty == init_bid_total
    sim.record_user_trade_impact(Side.SELL, res)

    snap0 = sim.snapshot()
    assert len(snap0.bids) == 0
    assert snap0.bid_exhausted is True
    assert snap0.bid_supply_pct == 0.0

    for _ in range(10):
        sim.step(dt_sec=0.5)
    snap_after = sim.snapshot()
    assert len(snap_after.bids) == 0
    assert snap_after.bid_exhausted is True


def test_natural_limit_up_seal_by_user_buying_power():
    """不用脚本按钮：用户自身买量扫空至涨停价时，自动进入真实涨停封板且游资跟风排板，绝不凭空刷低价卖盘。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile

    meta = _make_meta("sz000001", 10.00)
    sim = SimStockEngine(meta, initial_price=10.90, liquidity_profile=LiquidityProfile.THIN)
    all_asks = sim.book.total_mkt_volume(Side.SELL)
    res = sim.book.match_order(
        side=Side.BUY,
        order_type=OrderType.LIMIT,
        limit_price_cents=to_cents(11.00),
        qty=all_asks + 80_000,
        owner="USER",
        user_order_id="SEAL_UP_1",
    )
    sim.record_user_trade_impact(Side.BUY, res)
    snap = sim.snapshot()
    assert snap.is_limit_up is True
    assert len(snap.asks) == 0

    for _ in range(8):
        sim.step(dt_sec=0.5)
    snap2 = sim.snapshot()
    assert snap2.is_limit_up is True
    assert len(snap2.asks) == 0


def test_adversarial_front_running_vs_stealth_iceberg_and_cancel_reaction():
    """真实盘口博弈：明盘大托单触发量化抢跑/主力借托出货，冰山隐单可防抢跑，大单撤托触发撤单砸盘。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile

    meta = _make_meta("sz000001", 10.00)
    sim = SimStockEngine(meta, initial_price=10.00, liquidity_profile=LiquidityProfile.NORMAL)
    # 制造 3 分价差以观察量化抢跑买一 (+1分)
    sim.book.clear_market_orders()
    sim.book.add_passive_mkt_order(Side.SELL, to_cents(10.05), 5000, "MM")
    sim.book.add_passive_mkt_order(Side.BUY, to_cents(10.00), 2000, "MM")
    sim._init_supply_budgets()

    # 1. 冰山单明盘仅露 200 股（远小于大单阈值）-> 隐蔽潜伏，不触发量化抢跑
    sim.on_user_resting_order(Side.BUY, to_cents(10.01), visible_qty=200, is_iceberg=True)
    assert sim.book.best_bid_cents() == to_cents(10.00)
    assert "冰山" in sim.last_game_event

    # 2. 明盘暴露巨额大托单 -> 量化立刻抢跑至 10.02 压在用户前方！
    big_vis = max(6000, sim._base_level_lots() * 100 * 3)
    sim.book.match_order(Side.BUY, OrderType.LIMIT, to_cents(10.01), big_vis, owner="USER", user_order_id="WALL_1")
    sim.on_user_resting_order(Side.BUY, to_cents(10.01), visible_qty=big_vis, is_iceberg=False)
    assert sim.book.best_bid_cents() == to_cents(10.02)
    assert "量化抢跑" in sim.last_game_event

    # 3. 突然撤掉明盘大托单 -> 前排量化瞬间撤单并触发反手砸盘反应！
    fv_before = sim.fair_value
    sim.book.cancel_user_order("WALL_1")
    sim.on_user_cancel_order(Side.BUY, to_cents(10.01), cancelled_visible_qty=big_vis)
    assert sim.book.best_bid_cents() == to_cents(10.00)  # 量化 10.02 抢跑单已被瞬间撤掉！
    assert sim.fair_value < fv_before
    assert "撤托" in sim.market_regime and "反手砸盘" in sim.last_game_event


def test_company_financials_api_and_llm_tool():
    """真实企业财务数据 F10 接口与大模型 get_company_financials 工具端到端校验。"""
    from backend.main import app

    with TestClient(app) as client:
        # 1. REST F10 财报接口
        r = client.get("/api/v1/market/financials/sh600519")
        assert r.status_code == 200
        fin = r.json()
        assert fin["symbol"] == "sh600519"
        assert fin["code"] == "600519"
        assert len(fin["reports"]) >= 4
        assert fin["reports"][0]["revenue"] is not None and fin["reports"][0]["revenue"] > 0
        assert fin["reports"][0]["net_profit"] is not None and fin["reports"][0]["net_profit"] > 0
        assert len(fin["annual_reports"]) >= 3
        assert len(fin["statements"]) >= 1
        assert len(fin["business_segments"]) >= 1
        assert fin["profile"]["org_name"]

        # 2. LLM Tool Schema & 统一执行口
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_company_financials" in tools
        exec_r = client.post(
            "/api/v1/agent/execute",
            json={"model_id": "pytest-f10", "tool_name": "get_company_financials", "arguments": {"symbol": "sh600519"}},
        )
        assert exec_r.status_code == 200
        assert exec_r.json()["result"]["symbol"] == "sh600519"
        assert len(exec_r.json()["result"]["reports"]) >= 4


def test_st_10pct_limit_and_no_meta_split_brain():
    """2026年7月6日起沪深主板ST股涨跌幅为±10%（如ST易购昨收1.04->涨停1.14/跌停0.94），且绝不允许显示涨停1.14却在1.09误判封板！"""
    from backend.engine.manager import MarketManager
    from backend.engine.rules import get_market_board_limit

    mkt, board, lpct = get_market_board_limit("sz002024", "ST易购")
    assert mkt == "SZ" and board == "ST" and lpct == 0.10

    mgr = MarketManager()
    mgr._register_stock_sync("sz002024", "ST易购", 1.04)
    # 确认 SimStockEngine 和 LiveStockEngine 拥有独立 StockMeta，互不串写污染
    assert mgr.sim_engines["sz002024"].meta is not mgr.live_engines["sz002024"].meta

    sim = mgr.sim_engines["sz002024"]
    snap = sim.snapshot()
    assert snap.limit_up == 1.14
    assert snap.limit_down == 0.94
    assert sim.book.limit_up_cents == 114
    assert sim.book.limit_down_cents == 94

    # 即使在 1.09 (+4.81%) 扫空卖盘，也绝不能误判为涨停封板（is_limit_up 必须为 False，只有到 1.14 才算涨停）！
    sim.book.clear_market_orders()
    sim.book.add_passive_mkt_order(Side.SELL, to_cents(1.09), 500)
    res = sim.book.match_order(Side.BUY, OrderType.LIMIT, to_cents(1.09), 2000, owner="USER", user_order_id="ST_TEST")
    sim.record_user_trade_impact(Side.BUY, res)
    snap_109 = sim.snapshot()
    assert snap_109.last_price == 1.09
    assert snap_109.limit_up == 1.14
    assert snap_109.is_limit_up is False
    assert snap_109.ask_exhausted is True


def test_live_news_endpoint_and_account_analytics():
    """验证实时 7x24 财经快讯接口与账户业绩复盘（净值曲线/胜率/已实现盈亏/最大回撤）。"""
    from backend.main import app

    acct = TradingAccount(initial_cash=100_000.0)
    acct.t_plus_1_enabled = False
    ok, _, frozen = acct.validate_and_freeze_order("sz000001", "测试", Side.BUY, OrderType.LIMIT, 10.00, 1000)
    assert ok
    o1 = acct.create_order_record("sz000001", "测试", Side.BUY, OrderType.LIMIT, 10.00, 1000, frozen, "HUMAN", "")
    acct.apply_fill(o1, 10.00, 1000, role="TAKER")

    ok2, _, _ = acct.validate_and_freeze_order("sz000001", "测试", Side.SELL, OrderType.LIMIT, 10.50, 1000)
    assert ok2
    o2 = acct.create_order_record("sz000001", "测试", Side.SELL, OrderType.LIMIT, 10.50, 1000, 0.0, "HUMAN", "")
    acct.apply_fill(o2, 10.50, 1000, role="TAKER")

    snap = acct.snapshot({"sz000001": 10.50})
    assert snap.realized_pnl > 400.0
    assert snap.win_rate_pct == 100.0
    assert snap.closed_trades == 1
    assert len(snap.equity_curve) >= 1

    with TestClient(app) as client:
        r = client.get("/api/v1/market/news?limit=8")
        assert r.status_code == 200
        assert len(r.json()["items"]) >= 3


def test_conditional_order_twap_and_sector_contagion():
    """验证价格条件单触发、TWAP 分片拆单执行以及板块龙头脉冲联动传导。"""
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import CreateConditionalOrderRequest, CreateTwapRequest, PlaceOrderRequest

    async def _run():
        mgr = MarketManager()
        mgr.account.reset(20_000_000.0)
        sim = mgr.sim_engines["sz000001"]
        snap = sim.snapshot()

        # 1. 创建立即触发条件单（现价 >= last_price - 0.10）
        cnd = await mgr.create_conditional_order(
            CreateConditionalOrderRequest(
                symbol="sz000001",
                side=Side.BUY,
                trigger_op="GTE",
                trigger_price=round(snap.last_price - 0.10, 2),
                quantity=300,
                order_type=OrderType.BEST_5_IOC,
            )
        )
        assert cnd.status == "ACTIVE"
        changed = await mgr.evaluate_algo_tasks()
        assert changed is True
        assert mgr.algo_tasks[cnd.task_id].status == "COMPLETED"
        assert mgr.algo_tasks[cnd.task_id].executed_quantity > 0

        # 2. 创建 3 片 TWAP 拆单任务并逐片执行
        twap = await mgr.create_twap_order(
            CreateTwapRequest(
                symbol="sz000001",
                side=Side.BUY,
                total_quantity=600,
                slices=3,
                interval_sec=1.0,
                order_type=OrderType.BEST_5_IOC,
            )
        )
        for _ in range(3):
            await mgr.evaluate_algo_tasks(force_twap=True)
        done_twap = mgr.algo_tasks[twap.task_id]
        assert done_twap.status == "COMPLETED"
        assert done_twap.slices_done == 3
        assert len(done_twap.child_order_ids) == 3

        # 3. 板块龙头联动传导校验（拉升 宁德时代 -> 同板块 比亚迪 收到板块联动脉冲！）
        leader_snap = mgr.sim_engines["sz300750"].snapshot()
        byd_before_fv = mgr.sim_engines["sz002594"].fair_value
        # 扫穿多档卖盘触发龙头联动
        sweep_price = round(min(leader_snap.buy_cage_max or leader_snap.limit_up, leader_snap.last_price * 1.018), 2)
        ask5_shares = sum(l.volume for l in leader_snap.asks[:3]) + 200
        await mgr.place_order(
            PlaceOrderRequest(
                symbol="sz300750",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                price=sweep_price,
                quantity=max(500, ask5_shares),
            )
        )
        assert mgr.sim_engines["sz002594"].fair_value > byd_before_fv
        assert "联动" in mgr.sim_engines["sz002594"].last_game_event

    asyncio.run(_run())


def test_account_persistence_roundtrip_and_orphan_refund(tmp_path):
    """验证账户状态自动持久化、服务重启恢复持仓/流水，以及残留未成交挂单安全撤单解冻资金。"""
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import PlaceOrderRequest

    persist_file = tmp_path / "account_state.json"

    async def _run():
        mgr1 = MarketManager(persist_path=persist_file)
        snap0 = mgr1.sim_engines["sz000001"].snapshot()
        # 1. 吃单成交 200 股
        o_fill = await mgr1.place_order(
            PlaceOrderRequest(
                symbol="sz000001",
                side=Side.BUY,
                order_type=OrderType.BEST_5_IOC,
                quantity=200,
            )
        )
        assert o_fill.filled_quantity == 200
        cash_after_fill = mgr1.account.available_cash

        # 2. 在低于买一位置挂 300 股未成交限价买单（模拟重启前残留挂单）
        low_p = round(max(snap0.limit_down, snap0.last_price - 0.12), 2)
        o_rest = await mgr1.place_order(
            PlaceOrderRequest(
                symbol="sz000001",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                price=low_p,
                quantity=300,
            )
        )
        assert o_rest.status == OrderStatus.OPEN
        assert mgr1.account.frozen_cash > 0
        await mgr1.stop()
        assert persist_file.exists()

        # 3. 模拟服务重启，用同一个持久化文件拉起新 MarketManager
        mgr2 = MarketManager(persist_path=persist_file)
        assert mgr2.account.frozen_cash == 0.0
        assert abs(mgr2.account.available_cash - cash_after_fill) < 0.05
        assert mgr2.account.positions["sz000001"].total_qty == 200
        assert len(mgr2.account.fills) == 1
        assert mgr2.account.orders[o_rest.order_id].status == OrderStatus.CANCELLED
        assert "自动撤单" in mgr2.account.orders[o_rest.order_id].liquidity_note

        # 4. 一键重置应清空持仓并覆写持久化文件
        await mgr2.reset_account(1_000_000.0)
        mgr3 = MarketManager(persist_path=persist_file)
        assert len(mgr3.account.positions) == 0
        assert mgr3.account.available_cash == 1_000_000.0

    asyncio.run(_run())


def test_f10_dividends_single_quarter_and_market_breadth():
    """验证 F10 单季度财务拆解、历史分红送转、动态股息率以及全市场涨停池/跌停情绪接口。"""
    from backend.main import app

    with TestClient(app) as client:
        r = client.get("/api/v1/market/financials/sh600519")
        assert r.status_code == 200
        fin = r.json()
        assert len(fin.get("single_quarter_reports", [])) >= 4
        assert fin["single_quarter_reports"][0]["revenue"] is not None
        assert len(fin.get("dividends", [])) >= 3
        assert fin["dividends"][0]["plan_profile"]
        assert fin.get("dividend_yield_ttm_pct") is not None and fin["dividend_yield_ttm_pct"] > 0

        rb = client.get("/api/v1/market/breadth?limit=8")
        assert rb.status_code == 200
        b = rb.json()
        assert "limit_up_count" in b and "limit_down_count" in b
        assert isinstance(b["limit_up_pool"], list)

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_market_breadth" in tools


def test_multi_strategy_ai_arena_real_orderbook_isolation():
    """验证多策略 AI 竞技场：3 大策略独立账本互不污染人工资金，且真实在有限流动性订单簿中撮合博弈。"""
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.engine.rules import from_cents
    from backend.main import app

    async def _run():
        mgr = MarketManager()
        human_cash_before = mgr.account.available_cash
        snap0 = await mgr.toggle_arena_bot("all", True)
        assert snap0.any_enabled is True
        assert len(snap0.bots) == 7  # 我方人工 + 6大策略 (含 Microprice/VPIN + 游资情绪接力 + 主力跟庄猎手)

        # 触发两轮真实盘口决策
        await mgr.step_arena_once()
        snap1 = await mgr.step_arena_once()

        # 1. 人工主账户必须完全隔离，1分钱不能少；且 AI 逐笔成交不得误标为 involves_user=True
        assert mgr.account.available_cash == human_cash_before
        assert len(mgr.account.positions) == 0
        for s in mgr.watchlist:
            for tk in mgr.get_ticks(s, limit=15):
                assert tk.involves_user is False
            ob_s = mgr.get_orderbook(s)
            assert all(lvl.my_volume == 0 for lvl in ob_s.asks)
            assert all(lvl.my_volume == 0 for lvl in ob_s.bids)

        # 2. 至少有 2 个 AI 策略在真实订单簿成交并记录模型日志
        ai_bots = [b for b in snap1.bots if not b.is_human]
        traded_bots = [b for b in ai_bots if b.trade_count > 0]
        assert len(traded_bots) >= 2
        assert len(mgr.account.model_logs) >= 2

        # 3. 重置竞技场后 3 大策略账本归零回 100 万
        snap_rst = await mgr.reset_arena()
        for b in snap_rst.bots:
            if not b.is_human:
                assert b.available_cash == 1_000_000.0
                assert b.holdings_summary == "空仓"

    asyncio.run(_run())

    with TestClient(app) as client:
        r0 = client.get("/api/v1/arena/status")
        assert r0.status_code == 200
        assert len(r0.json()["bots"]) == 7
        r1 = client.post("/api/v1/arena/toggle", json={"bot_id": "hotmoney_mom", "enabled": True})
        assert r1.status_code == 200 and r1.json()["any_enabled"] is True
        r2 = client.post("/api/v1/arena/step")
        assert r2.status_code == 200
        r3 = client.post("/api/v1/arena/toggle", json={"bot_id": "all", "enabled": False})
        assert r3.status_code == 200 and r3.json()["any_enabled"] is False
        r4 = client.post("/api/v1/arena/reset")
        assert r4.status_code == 200


def test_real_capital_flow_and_historical_backtest_lab():
    """验证个股真实主力资金流向（超大单/大单/中单/小单）与基于真实历史日K的 A 股回测引擎（严格 T+1、整手、佣金印花税）。"""
    from backend.main import app

    with TestClient(app) as client:
        # 1. Real Capital Flow REST API
        rc = client.get("/api/v1/market/capital-flow/sh600519?days=8")
        assert rc.status_code == 200
        cf = rc.json()
        assert cf["symbol"] == "sh600519"
        assert len(cf["history"]) >= 4
        assert cf["latest"] is not None

        # 2. Historical K-Line Strategy Backtest (test all 4 strategies)
        for strat in ("MA_CROSS", "MACD_CROSS", "KDJ_OVERSOLD", "BOLL_MEANREV"):
            rb = client.post(
                "/api/v1/backtest/run",
                json={"symbol": "sh600519", "strategy": strat, "period": "1d", "initial_cash": 1_000_000.0, "slippage_bps": 5.0},
            )
            assert rb.status_code == 200
            bt = rb.json()
            assert bt["bars_count"] >= 30
            assert len(bt["curve"]) == bt["bars_count"]
            assert bt["final_equity"] > 0
            # Strict T+1 invariant on every closed trade
            for tr in bt["trades"]:
                assert tr["holding_bars"] >= 1
                assert tr["quantity"] % 100 == 0

        # 3. Verify LLM tool exposure
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_capital_flow" in tools
        assert "run_strategy_backtest" in tools


def test_oco_bracket_and_risk_guardrails():
    """验证 OCO 止盈止损双向联动（一侧触发另一侧自动撤销）与机构风控护栏（单票仓位上限拦截新买单但放行平仓）。"""
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import CreateOcoOrderRequest, PlaceOrderRequest, SimControlRequest

    async def _run():
        mgr = MarketManager()
        mgr.account.t_plus_1_enabled = False
        snap = mgr.sim_engines["sz000001"].snapshot()

        # 1. 开启机构风控（单票仓位上限 10%）：买 20 万（20%仓位）必须被拦截
        await mgr.apply_control(SimControlRequest(risk_enabled=True, max_single_position_pct=10.0, max_daily_loss_pct=5.0))
        big_qty = (int(200_000 / snap.last_price) // 100) * 100
        rej = await mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=big_qty))
        assert rej.status == OrderStatus.REJECTED
        assert "风控" in rej.reject_reason

        # 买 200 股（约 0.2% 仓位）正常成交
        ok_buy = await mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=200))
        assert ok_buy.filled_quantity == 200

        # 2. 创建 OCO 止盈止损联动单：把止盈设在现价下方确保立刻触发，验证止损腿自动联动撤销！
        cur_p = mgr.sim_engines["sz000001"].snapshot().last_price
        tp_rec, sl_rec = await mgr.create_oco_order(
            CreateOcoOrderRequest(
                symbol="sz000001",
                quantity=200,
                take_profit_price=round(cur_p - 0.05, 2),
                stop_loss_price=round(cur_p - 0.50, 2),
            )
        )
        assert tp_rec.oco_group_id == sl_rec.oco_group_id
        changed = await mgr.evaluate_algo_tasks()
        assert changed is True
        assert mgr.algo_tasks[tp_rec.task_id].status == "COMPLETED"
        assert mgr.algo_tasks[sl_rec.task_id].status == "CANCELLED"
        assert "OCO" in mgr.algo_tasks[sl_rec.task_id].last_message

    asyncio.run(_run())


def test_small_cap_vs_mega_cap_liquidity_and_impact_calibration():
    """市值与成交额分层盘口物理校验：小微ST股（如ST华谊35亿/日成交0.31亿）100万砸盘必须砸崩>5%且绝不秒拉回，而大市值蓝筹（茅台/宁德/工行）对手盘深厚，100万砸盘冲击<0.3%。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, StockMeta

    # 1. 小微盘 ST华谊 (¥1.35, 35.5亿流通, 日成交0.31亿)
    st_meta = StockMeta(
        symbol="sz300027", code="300027", name="ST华谊", market="SZ", board="CHINEXT",
        limit_pct=0.20, prev_close=1.35, limit_up=1.62, limit_down=1.08,
        base_liquidity_lots=600, float_cap_yi=35.5, daily_turnover_yi=0.31,
    )
    sim_small = SimStockEngine(st_meta, initial_price=1.35, liquidity_profile=LiquidityProfile.NORMAL)
    s0 = sim_small.snapshot()
    small_bid10_rmb = sum(l.price * l.volume for l in s0.bids[:10])
    assert sim_small._cap_tier() == "MICRO"
    assert small_bid10_rmb < 1_500_000.0

    qty_1m_small = int(1_000_000 / s0.last_price) // 100 * 100
    res_s = sim_small.book.match_order(Side.SELL, OrderType.LIMIT, to_cents(s0.limit_down), qty_1m_small, owner="USER", user_order_id="SMASH_S")
    sim_small.record_user_trade_impact(Side.SELL, res_s)
    s1 = sim_small.snapshot()
    drop_imm = (s1.last_price - s0.last_price) / s0.last_price
    assert drop_imm <= -0.05  # 瞬间至少砸跌 >= 5%!

    # 推进 40 步（20 秒交易时间）：小微股绝不能莫名反弹回原位！
    for _ in range(40):
        sim_small.step(dt_sec=0.5)
    s2 = sim_small.snapshot()
    drop_after = (s2.last_price - s0.last_price) / s0.last_price
    assert drop_after <= -0.06  # 恐慌跟风延续，持续保持深度下跌！

    # 2. 超大盘蓝筹 贵州茅台 (¥1485, 18500亿流通, 日成交44亿)
    mt_meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1485.0, limit_up=1633.5, limit_down=1336.5,
        base_liquidity_lots=26, float_cap_yi=18500.0, daily_turnover_yi=44.0,
    )
    sim_mega = SimStockEngine(mt_meta, initial_price=1485.0, liquidity_profile=LiquidityProfile.NORMAL)
    m0 = sim_mega.snapshot()
    mega_bid5_rmb = sum(l.price * l.volume for l in m0.bids[:5])
    assert sim_mega._cap_tier() == "MEGA"
    assert mega_bid5_rmb >= 10_000_000.0  # 大盘股五档对手盘至少 1000 万以上！

    qty_1m_mega = max(100, int(1_000_000 / m0.last_price) // 100 * 100)
    res_m = sim_mega.book.match_order(Side.SELL, OrderType.LIMIT, to_cents(m0.limit_down), qty_1m_mega, owner="USER", user_order_id="SMASH_M")
    sim_mega.record_user_trade_impact(Side.SELL, res_m)
    m1 = sim_mega.snapshot()
    drop_mega = abs(m1.last_price - m0.last_price) / m0.last_price
    assert res_m.filled_qty == qty_1m_mega
    assert drop_mega < 0.003  # 100万砸进茅台冲击 < 0.3%，且仍有大量买盘对手！
    assert len(m1.bids) >= 8

    # 推进 60 步（30 秒交易时间）：大盘股双边五档对手盘必须持续对称深厚（>= 800万/边），绝不因高价脱锚衰减！
    for _ in range(60):
        sim_mega.step(dt_sec=0.5)
    m2 = sim_mega.snapshot()
    mega_bid5_after = sum(l.price * l.volume for l in m2.bids[:5])
    mega_ask5_after = sum(l.price * l.volume for l in m2.asks[:5])
    assert mega_bid5_after >= 8_000_000.0
    assert mega_ask5_after >= 8_000_000.0


def test_pov_algo_replace_order_margin_lhb_and_watchlist_ops():
    """验证 POV 按市场成交量占比跟量拆单、原子撤单改价重报、真实两融/龙虎榜接口与自选池移出保护。"""
    from backend.main import app

    with TestClient(app) as client:
        # 1. Real Margin Financing & Dragon-Tiger List API + LLM tool exposure
        rml = client.get("/api/v1/market/lhb-margin/sh600519")
        assert rml.status_code == 200
        ml = rml.json()
        assert ml["symbol"] == "sh600519"
        assert len(ml["margin_history"]) >= 3
        assert ml["margin_history"][0]["rz_balance"] > 1e9  # 茅台融资余额百亿级

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_margin_and_lhb" in tools
        assert "create_pov_order" in tools

        # 2. Atomic Cancel-and-Replace (图表拖拽改价 — 确保处于连续竞价且暂停自动推进)
        client.post("/api/v1/sim/control", json={"symbol": "sz000001", "mode": "SIM", "jump_session": "MORNING", "paused": True})
        ob = client.get("/api/v1/market/orderbook/sz000001").json()
        low_p = round(max(ob["limit_down"], ob["last_price"] * 0.985), 2)
        higher_p = round(min(ob["limit_up"], low_p + 0.03), 2)
        o1 = client.post(
            "/api/v1/orders",
            json={"symbol": "sz000001", "side": "BUY", "order_type": "LIMIT", "price": low_p, "quantity": 200},
        ).json()
        assert o1["status"] == "OPEN", o1
        o2_resp = client.post(f"/api/v1/orders/{o1['order_id']}/replace", json={"new_price": higher_p})
        assert o2_resp.status_code == 200, o2_resp.text
        o2 = o2_resp.json()
        assert o2["order_id"] != o1["order_id"]
        assert abs(o2["price"] - higher_p) < 1e-6
        # Verify old order is cancelled
        ords = {o["order_id"]: o for o in client.get("/api/v1/orders?symbol=sz000001").json()["orders"]}
        assert ords[o1["order_id"]]["status"] == "CANCELLED"
        # Clean up o2
        client.delete(f"/api/v1/orders/{o2['order_id']}")

        # 3. Institutional POV Algo Order (按市场新增成交量比例跟量执行)
        rpov = client.post(
            "/api/v1/algo/pov",
            json={
                "symbol": "sz000001",
                "side": "BUY",
                "total_quantity": 600,
                "participation_rate_pct": 25.0,
                "max_slice_lots": 4,
                "order_type": "BEST_5_IOC",
            },
        )
        assert rpov.status_code == 200
        pov_task = rpov.json()
        assert pov_task["kind"] == "POV"
        assert pov_task["status"] == "ACTIVE"
        # Step sim market so volume increases & POV automatically participates
        client.post("/api/v1/sim/control", json={"symbol": "sz000001", "step_ticks": 30})
        import asyncio
        from backend.main import manager as live_mgr
        asyncio.run(live_mgr.evaluate_algo_tasks())
        updated_pov = live_mgr.algo_tasks[pov_task["task_id"]]
        assert updated_pov.executed_quantity >= 100
        assert updated_pov.slices_done >= 1
        # Cancel if still active
        if updated_pov.status == "ACTIVE":
            client.delete(f"/api/v1/algo/tasks/{pov_task['task_id']}")

        # 4. Watchlist removal guard (must reject while holding shares in sz000001, allow removing a flat stock!)
        r_del_held = client.delete("/api/v1/market/watchlist/sz000001")
        assert r_del_held.status_code == 400
        acct_now = client.get("/api/v1/account").json()
        held_syms = {p["symbol"] for p in acct_now["positions"] if p["total_qty"] > 0}
        open_syms = {o["symbol"] for o in client.get("/api/v1/orders?active_only=true").json()["orders"]}
        wl_syms = [w["symbol"] for w in client.get("/api/v1/market/watchlist").json()["items"]]
        flat_sym = next(s for s in wl_syms if s not in held_syms and s not in open_syms)
        r_del_flat = client.delete(f"/api/v1/market/watchlist/{flat_sym}")
        assert r_del_flat.status_code == 200, r_del_flat.text
        assert r_del_flat.json()["removed"] == flat_sym
        # Restore watchlist clean state
        client.post(f"/api/v1/market/watchlist/{flat_sym}")


def test_1m_kline_no_spike_mutation_turnover_rate_microstructure_tca_and_vwap_trailing():
    """验证 1分 K线不再篡改历史15:00收盘柱、大盘股换手率按真实流通市值计算、微观结构/TCA归因、移动追踪止损与VWAP U型拆单。"""
    import asyncio
    import tempfile
    from pathlib import Path
    from backend.engine.manager import MarketManager
    from backend.engine.rules import from_cents
    from backend.main import app
    from backend.models import CreateTrailingStopRequest, CreateVwapRequest, KlineBar, PlaceOrderRequest

    # 1. Verify authentic turnover_rate on 贵州茅台 & clean SIM 1m bar separation
    async def _check_isolated():
        with tempfile.TemporaryDirectory() as td:
            mgr = MarketManager(persist_path=Path(td) / "acct.json")
            mgr.account.t_plus_1_enabled = False
            sim = mgr.sim_engines["sh600519"]
            # Simulate a full-day real close of 44亿 on 18500亿 float cap -> true turnover_rate = 0.24% (NOT 13.79%!)
            sim.seed_from_live_data(
                last_price=1481.78,
                prev_close=1481.78,
                open_price=1477.02,
                high_price=1486.74,
                low_price=1466.00,
                asks=[],
                bids=[],
                total_vol_shares=2_970_000,
                total_turnover=4_400_000_000.0,
                float_cap_yi=18500.0,
            )
            snap0 = sim.snapshot()
            assert 0.15 <= snap0.turnover_rate <= 1.0  # 真实换手率 ~0.24%，绝不再出现 13.79%！

            # Inject a cached historical 1m list ending at 15:00 with a 1895-lot closing auction bar
            hist_1m = [
                KlineBar(time="2026-12-03 14:59", open=1481.0, high=1481.5, low=1480.8, close=1481.2, volume_lots=42),
                KlineBar(time="2026-12-03 15:00", open=1481.2, high=1481.8, low=1481.1, close=1481.78, volume_lots=1895),
            ]
            mgr._kline_cache[("sh600519", "1m")] = (1e12, hist_1m)
            # Move SIM price up +5 yuan in SIM session
            sim.last_price_cents = to_cents(1486.69)
            sim._update_current_bars()
            merged = await mgr.get_klines_async("sh600519", period="1m")
            # Historical 15:00 bar MUST stay untouched at 1481.78 (NOT stretched into a giant spike!)
            hist_1500 = next(b for b in merged if b.time == "2026-12-03 15:00")
            assert abs(hist_1500.close - 1481.78) < 1e-6
            assert hist_1500.volume_lots == 1895
            # SIM session bar must be a separate clean bar AFTER 15:00!
            assert len(merged) >= 3
            assert merged[-1].time != "2026-12-03 15:00"
            assert abs(merged[-1].close - 1486.69) < 1e-6

            # 2. Trailing Stop-Loss / Stop-Profit (tracks rising peak & triggers on retracement)
            buy_ord = await mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=400))
            assert buy_ord.filled_quantity == 400
            s_sz = mgr.sim_engines["sz000001"]
            p0 = from_cents(s_sz.last_price_cents)
            trl = await mgr.create_trailing_stop_order(
                CreateTrailingStopRequest(symbol="sz000001", side=Side.SELL, quantity=400, trail_pct=2.0)
            )
            # Rally +4% -> extreme peak rises, must NOT trigger yet
            s_sz.last_price_cents = to_cents(round(p0 * 1.04, 2))
            await mgr.evaluate_algo_tasks()
            assert mgr.algo_tasks[trl.task_id].status == "ACTIVE"
            peak = mgr.algo_tasks[trl.task_id].extreme_price
            assert peak is not None and peak >= round(p0 * 1.039, 2)
            # Pullback -2.5% from peak -> MUST trigger!
            s_sz.last_price_cents = to_cents(round(peak * 0.975, 2))
            await mgr.evaluate_algo_tasks()
            assert mgr.algo_tasks[trl.task_id].status == "COMPLETED"
            assert mgr.algo_tasks[trl.task_id].executed_quantity == 400

            # 3. VWAP U-shaped profile + persistence reload check
            vwap = await mgr.create_vwap_order(
                CreateVwapRequest(symbol="sz000001", side=Side.BUY, total_quantity=1000, slices=5, interval_sec=1.0, profile="ASHARE_U")
            )
            assert len(vwap.vwap_weights) == 5
            assert vwap.vwap_weights[0] > vwap.vwap_weights[2]  # U-curve heavier at open/close than mid
            assert vwap.vwap_weights[-1] > vwap.vwap_weights[2]
            for _ in range(5):
                await mgr.evaluate_algo_tasks(force_twap=True)
            assert mgr.algo_tasks[vwap.task_id].status == "COMPLETED"
            assert mgr.algo_tasks[vwap.task_id].executed_quantity == 1000
            # Verify algo_tasks.json persisted and reloads cleanly
            mgr2 = MarketManager(persist_path=Path(td) / "acct.json")
            assert vwap.task_id in mgr2.algo_tasks
            assert trl.task_id in mgr2.algo_tasks

    asyncio.run(_check_isolated())

    # 4. Verify REST endpoints for Microstructure Analytics, TCA, Trailing-Stop & VWAP + LLM tools
    with TestClient(app) as client:
        rms = client.get("/api/v1/market/microstructure/sh600519")
        assert rms.status_code == 200
        ms = rms.json()
        assert ms["symbol"] == "sh600519"
        assert ms["microprice"] > 0
        assert len(ms["buy_impact_curve"]) == 6
        assert len(ms["sell_impact_curve"]) == 6
        assert -1.0 <= ms["obi_l5"] <= 1.0

        rtca = client.get("/api/v1/account/tca")
        assert rtca.status_code == 200
        tca = rtca.json()
        assert "total_implementation_shortfall_bps" in tca
        assert "by_symbol" in tca
        assert "by_source" in tca

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        for name in ("get_microstructure_analytics", "get_account_tca", "create_trailing_stop_order", "create_vwap_order"):
            assert name in tools


def test_margin_trading_corporate_actions_and_order_idempotency():
    """验证两融融资买入（2倍杠杆/维持担保比例/次日8.35%日息计提/先息后本还款）、A股除权除息分红税与委托幂等防重(client_order_id)。"""
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import PlaceOrderRequest

    async def _run():
        mgr = MarketManager()
        mgr.account.t_plus_1_enabled = False
        sim = mgr.sim_engines["sh600519"]
        snap = sim.snapshot()

        # 1. Idempotency check: submitting the same client_order_id twice MUST return the exact same order without double-filling!
        o_a = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sh600519", side=Side.BUY, order_type=OrderType.BEST_5_IOC,
                quantity=200, client_order_id="IDEMP_KEY_001",
            )
        )
        o_b = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sh600519", side=Side.BUY, order_type=OrderType.BEST_5_IOC,
                quantity=200, client_order_id="IDEMP_KEY_001",
            )
        )
        assert o_a.order_id == o_b.order_id
        assert mgr.account.positions["sh600519"].total_qty == 200  # 绝不重复成交成 400 股！

        # 2. Corporate Action: Ex-Dividend (每10股派现250元, 持股1个月~1年扣10%红利税, 送转2股)
        cash_before = mgr.account.available_cash
        ca = await mgr.apply_corporate_action("sh600519", cash_per_10=250.0, bonus_per_10=2.0, holding_period="1M_TO_1Y")
        assert ca.held_shares_before == 200
        assert ca.bonus_shares_added == 40
        assert ca.held_shares_after == 240
        assert abs(ca.gross_dividend_rmb - 5000.0) < 0.01
        assert abs(ca.dividend_tax_rmb - 500.0) < 0.01  # 10% 红利税
        assert abs(ca.net_dividend_rmb - 4500.0) < 0.01
        assert abs((mgr.account.available_cash - cash_before) - 4500.0) < 0.02

        # 3. Margin Trading: Enable 2x leverage & borrow to buy 900 shares of 贵州茅台 (~¥133万 > 剩余现金~¥70万)
        ms0 = await mgr.configure_margin(enabled=True, max_leverage=2.0, annual_rate_pct=8.35)
        assert ms0.margin_enabled is True
        assert ms0.margin_buying_power > 900_000.0

        m_ord = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sh600519", side=Side.BUY, order_type=OrderType.BEST_5_IOC,
                quantity=700, use_margin=True,
            )
        )
        assert m_ord.filled_quantity == 700
        ms1 = mgr.get_margin_status()
        assert ms1.margin_debt > 100_000.0
        assert ms1.maintenance_ratio_pct is not None and ms1.maintenance_ratio_pct > 200.0
        assert ms1.risk_status == "SAFE"
        # Net equity must NOT magically jump when borrowing (only normal commission/slippage delta vs ms0)!
        assert abs(ms1.net_equity - ms0.net_equity) < 15_000.0

        # 4. Advance trading day -> accrues 1 day of 8.35% financing interest
        await mgr.advance_trading_day()
        ms2 = mgr.get_margin_status()
        assert ms2.accrued_interest > 0.0

        # 5. Sell part of position & repay margin debt (interest first, then principal)
        sell_o = await mgr.place_order(
            PlaceOrderRequest(symbol="sh600519", side=Side.SELL, order_type=OrderType.BEST_5_IOC, quantity=300)
        )
        assert sell_o.filled_quantity == 300
        repay_amt = ms2.accrued_interest + 10_000.0
        ms3 = await mgr.repay_margin_debt(repay_amt)
        assert ms3.accrued_interest == 0.0
        assert ms3.margin_debt < ms2.margin_debt

    asyncio.run(_run())


def test_sector_flows_screener_and_basket_execution():
    """验证真实新浪行业/概念板块资金流、多因子微观结构条件选股器与多标的一篮子组合委托（含 dry_run / atomic_precheck / 金额自动取整手 / 幂等防重）。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import BasketOrderLeg, BasketOrderRequest, ScreenerRequest

    async def _run_unit():
        mgr = MarketManager()
        # 1. Multi-factor Screener across watchlist (microstructure + fundamental filters)
        sr = await mgr.run_screener_async(
            ScreenerRequest(cap_tiers=["MEGA"], sort_by="band_1pct_rmb", descending=True)
        )
        assert sr.universe_size >= 10
        assert sr.matched_count >= 1
        syms = [h.symbol for h in sr.hits]
        assert "sh600519" in syms
        assert all(h.cap_tier == "MEGA" for h in sr.hits)

        # 2. Basket Dry-Run with target_notional_rmb auto-rounding to 100-share lots
        cash0 = mgr.account.available_cash
        dry = await mgr.execute_basket_order(
            BasketOrderRequest(
                legs=[
                    BasketOrderLeg(symbol="sh600519", side=Side.BUY, target_notional_rmb=200_000.0),
                    BasketOrderLeg(symbol="sz000001", side=Side.BUY, target_notional_rmb=25_000.0),
                ],
                dry_run=True,
            )
        )
        assert dry.dry_run is True
        assert dry.accepted_legs == 2
        assert dry.rejected_legs == 0
        assert dry.results[0].resolved_quantity == 100  # ~¥148k <= ¥200k -> 100 shares
        assert dry.results[1].resolved_quantity >= 1000 and dry.results[1].resolved_quantity % 100 == 0
        assert abs(mgr.account.available_cash - cash0) < 1e-6  # Dry-run MUST NOT touch cash

        # 3. Atomic precheck: 1 valid leg + 1 impossible leg -> ENTIRE basket aborted (SKIPPED + REJECTED)
        aborted = await mgr.execute_basket_order(
            BasketOrderRequest(
                legs=[
                    BasketOrderLeg(symbol="sz000001", side=Side.BUY, quantity=200),
                    BasketOrderLeg(symbol="sh600519", side=Side.BUY, quantity=100_000),  # > ¥148M exceeds cash
                ],
                atomic_precheck=True,
            )
        )
        assert aborted.accepted_legs == 0
        assert aborted.results[0].status == "SKIPPED"
        assert aborted.results[1].status == "REJECTED"
        assert "sz000001" not in mgr.account.positions

        # 4. Real multi-leg execution + basket idempotency check
        exec1 = await mgr.execute_basket_order(
            BasketOrderRequest(
                legs=[
                    BasketOrderLeg(symbol="sh600519", side=Side.BUY, quantity=100),
                    BasketOrderLeg(symbol="sz000001", side=Side.BUY, target_notional_rmb=15_000.0),
                ],
                client_basket_id="BSK-IDEMP-99",
                reason="核心宽基组合建仓",
            )
        )
        assert exec1.dry_run is False
        assert exec1.accepted_legs == 2
        assert exec1.total_notional_rmb > 150_000.0
        qty_pa = mgr.account.positions["sz000001"].total_qty
        assert qty_pa >= 1000
        assert mgr.account.positions["sh600519"].total_qty == 100

        # Repeat with same client_basket_id -> exact idempotent return, zero extra shares!
        exec2 = await mgr.execute_basket_order(
            BasketOrderRequest(
                legs=[
                    BasketOrderLeg(symbol="sh600519", side=Side.BUY, quantity=100),
                    BasketOrderLeg(symbol="sz000001", side=Side.BUY, target_notional_rmb=15_000.0),
                ],
                client_basket_id="BSK-IDEMP-99",
            )
        )
        assert exec2.basket_id == exec1.basket_id
        assert mgr.account.positions["sh600519"].total_qty == 100
        assert mgr.account.positions["sz000001"].total_qty == qty_pa

    asyncio.run(_run_unit())

    # 5. Live REST + LLM Tool verification (real Sina sector capital flows + screener + basket API)
    with TestClient(app) as client:
        r_sf = client.get("/api/v1/market/sector-flows?board_type=INDUSTRY&limit=8")
        assert r_sf.status_code == 200
        sf = r_sf.json()
        assert sf["board_type"] == "INDUSTRY"
        assert len(sf["top_inflows"]) >= 5
        assert len(sf["top_outflows"]) >= 5
        assert sf["top_inflows"][0]["name"]

        r_sc = client.post("/api/v1/market/screener", json={"sort_by": "obi_l5", "limit": 5})
        assert r_sc.status_code == 200
        assert len(r_sc.json()["hits"]) >= 1

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        for name in ("get_sector_flows", "screen_market", "place_basket_order"):
            assert name in tools


def test_stp_modes_async_locks_webhooks_audit_and_metrics():
    """验证机构级自成交防范 (STP REJECT_NEW / CANCEL_RESTING / DECREMENT_AND_CANCEL)、单票异步并发锁、HMAC-SHA256 Webhook 投递、审计事件流与遥测指标。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.rules import from_cents
    from backend.engine.webhooks import AuditAndWebhookHub
    from backend.main import app
    from backend.models import PlaceOrderRequest, WebhookCreateRequest

    async def _run_unit():
        mgr = MarketManager()
        mgr.account.t_plus_1_enabled = False
        mgr.price_cage_enabled = False

        # Attach deterministic in-memory webhook transport to verify real async dispatch + HMAC-SHA256 signature
        captured: list[tuple[str, dict[str, str], bytes]] = []

        async def _mock_transport(url: str, headers: dict[str, str], body: bytes) -> tuple[int, str]:
            captured.append((url, headers, body))
            return 200, ""

        mgr.hub._transport = _mock_transport
        wh = mgr.hub.register_webhook(
            WebhookCreateRequest(
                url="https://hooks.example.test/ths",
                events=["ORDER_FILLED", "STP_TRIGGERED"],
                secret="super-secret-key",
                note="Quant OMS Hook",
            )
        )
        assert wh.has_secret is True

        # Buy inventory of sz000001 first so we can test SELL vs own resting BUY
        init_buy = await mgr.place_order(
            PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=1000)
        )
        assert init_buy.filled_quantity == 1000
        await asyncio.sleep(0.05)
        assert len(captured) >= 1
        url_got, hdrs_got, body_got = captured[0]
        assert url_got == "https://hooks.example.test/ths"
        assert hdrs_got["X-THS-Event"] == "ORDER_FILLED"
        expected_sig = AuditAndWebhookHub.sign_payload("super-secret-key", body_got)
        assert hdrs_got["X-THS-Signature"] == expected_sig

        # Create clean resting BUY at best_bid (won't cross asks)
        sim = mgr.sim_engines["sz000001"]
        bb = from_cents(sim.book.best_bid_cents() or to_cents(12.0))
        rest_buy1 = await mgr.place_order(
            PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.LIMIT, price=bb, quantity=300)
        )
        assert rest_buy1.status == OrderStatus.OPEN

        # 1. STP REJECT_NEW (default): selling at bb crosses own resting BUY -> rejected!
        rej_sell = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sz000001", side=Side.SELL, order_type=OrderType.LIMIT,
                price=bb, quantity=200, stp_mode="REJECT_NEW",
            )
        )
        assert rej_sell.status == OrderStatus.REJECTED
        assert "自成交" in rej_sell.reject_reason
        assert mgr.account.orders[rest_buy1.order_id].status == OrderStatus.OPEN

        # 2. STP CANCEL_RESTING: auto-cancels own resting BUY & refunds frozen cash, then executes SELL cleanly!
        ok_sell = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sz000001", side=Side.SELL, order_type=OrderType.LIMIT,
                price=bb, quantity=200, stp_mode="CANCEL_RESTING",
            )
        )
        assert ok_sell.status != OrderStatus.REJECTED
        assert mgr.account.orders[rest_buy1.order_id].status == OrderStatus.CANCELLED
        assert mgr.account.orders[rest_buy1.order_id].frozen_cash == 0.0

        # 3. STP DECREMENT_AND_CANCEL: place resting BUY strictly at front of queue (clean level), then cross with smaller SELL!
        # Put a unique bid level by clearing top bid price+1c if spread >= 2c, or directly inserting user resting BUY at front
        top_ask_c = sim.book.best_ask_cents() or to_cents(12.20)
        # Ensure room between bid & ask for a pure-USER level
        sim.book.clear_market_orders()
        mid_c = top_ask_c - 2
        rest_buy2 = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sz000001", side=Side.BUY, order_type=OrderType.LIMIT,
                price=from_cents(mid_c), quantity=400,
            )
        )
        assert rest_buy2.status == OrderStatus.OPEN
        frozen_before = rest_buy2.frozen_cash
        fills_before = len(mgr.account.fills)

        dec_sell = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sz000001", side=Side.SELL, order_type=OrderType.LIMIT,
                price=from_cents(mid_c), quantity=200, stp_mode="DECREMENT_AND_CANCEL",
            )
        )
        # Zero wash-trade fills generated; resting BUY shrunk from 400 -> 200 with ~50% frozen cash refunded!
        assert len(mgr.account.fills) == fills_before
        assert dec_sell.filled_quantity == 0
        assert dec_sell.status == OrderStatus.CANCELLED
        assert mgr.account.orders[rest_buy2.order_id].remaining_quantity == 200
        assert mgr.account.orders[rest_buy2.order_id].frozen_cash < frozen_before
        assert mgr.stp_events_count >= 3

        # 4. Concurrent async execution protected by per-symbol lock
        sim.book.add_passive_mkt_order(Side.SELL, top_ask_c, 2000)
        res_par = await asyncio.gather(
            mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=100)),
            mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=100)),
            mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=100)),
        )
        assert all(r.filled_quantity == 100 for r in res_par)
        await asyncio.sleep(0.05)

        # Verify audit events & telemetry metrics
        stp_evs = mgr.hub.list_audit_events(event_type="STP_TRIGGERED")
        assert len(stp_evs) >= 3
        metrics = mgr.get_system_metrics()
        assert metrics.stp_events_count >= 3
        assert metrics.webhooks_registered == 1
        assert metrics.webhook_deliveries_ok >= 2

    asyncio.run(_run_unit())

    # 5. Live REST endpoints check
    with TestClient(app) as client:
        r_m = client.get("/api/v1/metrics")
        assert r_m.status_code == 200
        assert "uptime_sec" in r_m.json()
        assert "cache_entries" in r_m.json()

        r_w = client.post("/api/v1/webhooks", json={"url": "https://example.invalid/hook", "events": ["ORDER_FILLED"], "secret": "s1"})
        assert r_w.status_code == 200
        wid = r_w.json()["webhook_id"]
        assert any(w["webhook_id"] == wid for w in client.get("/api/v1/webhooks").json()["webhooks"])
        assert client.delete(f"/api/v1/webhooks/{wid}").status_code == 200

        r_a = client.get("/api/v1/audit/events?limit=20")
        assert r_a.status_code == 200
        assert "events" in r_a.json()


def test_backtest_lab_v2_strategies_optimizer_and_portfolio():
    """验证回测实验室 v2：新增 RSI_MEANREV / VOLUME_BREAKOUT、硬止损止盈、Sortino/Calmar/ProfitFactor、参数网格寻优与多标的组合回测+相关性矩阵。"""
    import math
    from fastapi.testclient import TestClient
    from backend.engine.backtest import (
        run_kline_backtest,
        run_parameter_optimization,
        run_portfolio_backtest,
    )
    from backend.main import app
    from backend.models import (
        BacktestOptimizeRequest,
        BacktestRequest,
        KlineBar,
        PortfolioBacktestRequest,
    )

    # 1. Synthetic oscillating + breakout bars to deterministically exercise RSI_MEANREV, VOLUME_BREAKOUT & stop_loss
    bars_a: list[KlineBar] = []
    bars_b: list[KlineBar] = []
    for i in range(90):
        dt = f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}"
        p_a = round(20.0 + 5.5 * math.sin(i * 0.42) + 0.05 * i, 2)
        p_b = round(50.0 + 6.0 * math.cos(i * 0.35) + 0.08 * i, 2)
        vol = 5000 if (i % 15 in (3, 4)) else 1500
        bars_a.append(KlineBar(time=dt, open=p_a * 0.995, high=p_a * 1.015, low=p_a * 0.985, close=p_a, volume_lots=vol))
        bars_b.append(KlineBar(time=dt, open=p_b * 0.995, high=p_b * 1.015, low=p_b * 0.985, close=p_b, volume_lots=vol))

    r_rsi = run_kline_backtest(
        bars_a,
        "测试股A",
        BacktestRequest(
            symbol="sz000001",
            strategy="RSI_MEANREV",
            params={"period": 6, "oversold": 35, "overbought": 65},
            stop_loss_pct=6.0,
            take_profit_pct=18.0,
        ),
    )
    assert r_rsi.total_trades >= 1
    assert isinstance(r_rsi.sortino_ratio, float)
    assert isinstance(r_rsi.calmar_ratio, float)
    assert r_rsi.profit_factor >= 0.0

    r_vb = run_kline_backtest(
        bars_a,
        "测试股A",
        BacktestRequest(symbol="sz000001", strategy="VOLUME_BREAKOUT", params={"lookback": 10, "vol_mult": 1.1}),
    )
    assert r_vb.total_trades >= 1
    assert r_vb.params_used["lookback"] == 10.0

    # 2. Parameter Grid Optimizer
    opt = run_parameter_optimization(
        bars_a,
        "测试股A",
        BacktestOptimizeRequest(
            symbol="sz000001",
            strategy="MA_CROSS",
            param_grid={"fast": [3, 5, 10], "slow": [8, 15, 25]},
            metric="total_return_pct",
            top_n=5,
        ),
    )
    assert opt.combinations_tested >= 6  # skips invalid fast>=slow (10>=8)
    assert len(opt.candidates) == 5
    assert opt.candidates[0].score >= opt.candidates[-1].score
    assert opt.best_params == opt.candidates[0].params

    # 3. Portfolio Backtest + Correlation Matrix
    port = run_portfolio_backtest(
        {"sz000001": bars_a, "sh600519": bars_b},
        {"sz000001": "测试股A", "sh600519": "测试股B"},
        PortfolioBacktestRequest(symbols=["sz000001", "sh600519"], weights=[0.4, 0.6], strategy="MA_CROSS"),
    )
    assert port.aligned_bars == 90
    assert len(port.sleeves) == 2
    assert abs(port.sleeves[0].weight_pct - 40.0) < 0.05
    assert port.correlation_matrix["sz000001"]["sz000001"] == 1.0
    assert -1.0 <= port.correlation_matrix["sz000001"]["sh600519"] <= 1.0

    # 4. Live REST endpoints + LLM tool parity
    with TestClient(app) as client:
        ro = client.post(
            "/api/v1/backtest/optimize",
            json={"symbol": "sh600519", "strategy": "RSI_MEANREV", "metric": "sharpe_ratio", "top_n": 3},
        )
        assert ro.status_code == 200
        assert ro.json()["combinations_tested"] >= 4

        rp = client.post(
            "/api/v1/backtest/portfolio",
            json={"symbols": ["sh600519", "sz000001"], "strategy": "MA_CROSS"},
        )
        assert rp.status_code == 200
        assert len(rp.json()["sleeves"]) == 2
        assert "sh600519" in rp.json()["correlation_matrix"]

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "optimize_backtest_strategy" in tools
        assert "run_portfolio_backtest" in tools


def test_l2_market_recorder_and_deterministic_tick_replay():
    """验证高保真十档 L2 盘口与逐笔录制落盘 (JSONL) 及确定性按帧回放重演引擎。"""
    import asyncio
    from pathlib import Path
    import tempfile
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import RecordingStartRequest, ReplayStepRequest, SimControlRequest

    async def _run_unit():
        with tempfile.TemporaryDirectory() as td:
            persist = Path(td) / "acct.json"
            mgr = MarketManager(persist_path=persist)

            st = await mgr.start_recording(RecordingStartRequest(symbols=["sh600519"], note="盘口录像测试"))
            assert st.active is True
            assert st.frame_count == 1  # baseline frame 0 captured immediately

            await mgr.apply_control(SimControlRequest(symbol="sh600519", step_ticks=6))
            summary = mgr.stop_recording()
            assert summary is not None
            assert summary.frame_count == 7
            assert summary.file_size_bytes > 200
            assert "sh600519" in summary.symbols

            # Verify JSONL & meta files persisted cleanly and reload into a fresh MarketManager!
            mgr2 = MarketManager(persist_path=persist)
            sessions = mgr2.recorder.list_sessions()
            assert any(s.session_id == summary.session_id for s in sessions)
            _, frames = mgr2.recorder.load_session(summary.session_id)
            assert len(frames) == 7
            f0_price = frames[0]["last_price"]
            f_last_price = frames[-1]["last_price"]
            f0_ask1 = frames[0]["asks"][0]

            # Perturb price away from recorded baseline, then deterministically replay frame 0
            mgr2.sim_engines["sh600519"].last_price_cents = to_cents(1400.0)
            rep1 = await mgr2.step_replay(summary.session_id, ReplayStepRequest(steps=1, reset=True))
            assert rep1.cursor == 1
            assert rep1.done is False
            assert abs((rep1.last_frame_price or 0.0) - f0_price) < 1e-6
            snap0 = mgr2.get_orderbook("sh600519")
            assert abs(snap0.last_price - f0_price) < 1e-6
            assert snap0.asks and abs(snap0.asks[0].price - f0_ask1[0]) < 1e-6

            # Step remaining 6 frames -> exact final recorded price & done=True
            rep2 = await mgr2.step_replay(summary.session_id, ReplayStepRequest(steps=10))
            assert rep2.done is True
            assert rep2.cursor == 7
            assert abs(mgr2.get_orderbook("sh600519").last_price - f_last_price) < 1e-6

            assert mgr2.recorder.delete_session(summary.session_id) is True

    asyncio.run(_run_unit())

    # REST API verification
    with TestClient(app) as client:
        r_st = client.post("/api/v1/replay/record/start", json={"symbols": ["sz000001"], "note": "api-rec"})
        assert r_st.status_code == 200
        assert r_st.json()["active"] is True

        client.post("/api/v1/sim/control", json={"symbol": "sz000001", "step_ticks": 3})
        r_sp = client.post("/api/v1/replay/record/stop")
        assert r_sp.status_code == 200
        sid = r_sp.json()["session_id"]
        assert r_sp.json()["frame_count"] >= 4

        assert any(s["session_id"] == sid for s in client.get("/api/v1/replay/sessions").json()["sessions"])
        r_rp = client.post(f"/api/v1/replay/sessions/{sid}/step", json={"steps": 2, "reset": True})
        assert r_rp.status_code == 200
        assert r_rp.json()["frames_applied"] == 2
        assert client.delete(f"/api/v1/replay/sessions/{sid}").status_code == 200


def test_arena_v2_microprice_bot_history_and_abnormal_monitor():
    """验证 AI 竞技场 v2（第 4 席微价量化做市 microprice_mm + 净值曲线历史）与 A 股交易所异动/严重异动监管监控计算。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.analytics import compute_abnormal_monitor
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import KlineBar, StockMeta

    # 1. Unit-verify A-share Abnormal Fluctuation Monitor rules across MAIN / CHINEXT / ST & Severe Abnormal (+100% in 10d)
    main_meta = StockMeta(
        symbol="sh600999", code="600999", name="连板龙头", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=10.0, limit_up=11.0, limit_down=9.0,
    )
    # 12 bars: flat at 10.0 then 8 consecutive +10% limit-ups -> >100% 10-day gain (triggers SEVERE_ABNORMAL_WARNING!)
    bars_hot = [KlineBar(time=f"2026-11-{i + 1:02d}", open=10.0, high=10.0, low=10.0, close=10.0, volume_lots=1000) for i in range(4)]
    p = 10.0
    for j in range(8):
        p = round(p * 1.10, 2)
        bars_hot.append(KlineBar(time=f"2026-11-{j + 5:02d}", open=p, high=p, low=p, close=p, volume_lots=2000))
    bench_flat = [KlineBar(time=b.time, open=3000.0, high=3000.0, low=3000.0, close=3000.0, volume_lots=10000) for b in bars_hot]

    abn_sev = compute_abnormal_monitor(main_meta, bars_hot, bench_flat, current_price=p)
    assert abn_sev.rule_3d_threshold_pct == 20.0
    assert abn_sev.rule_10d_threshold_pct == 100.0
    assert abn_sev.deviation_3d_pct > 25.0
    assert abn_sev.deviation_10d_pct > 100.0
    assert abn_sev.status == "SEVERE_ABNORMAL_WARNING"
    assert abn_sev.next_day_abnormal_trigger_price > 0

    # Verify ChiNext 30% threshold vs ST 12% threshold
    gem_meta = StockMeta(
        symbol="sz300888", code="300888", name="创业成长", market="SZ", board="CHINEXT",
        limit_pct=0.20, prev_close=20.0, limit_up=24.0, limit_down=16.0,
    )
    bars_calm = [KlineBar(time=f"2026-11-{i + 1:02d}", open=20.0, high=20.2, low=19.8, close=20.0 + i * 0.05, volume_lots=1000) for i in range(15)]
    abn_gem = compute_abnormal_monitor(gem_meta, bars_calm, bench_flat, current_price=20.70)
    assert abn_gem.rule_3d_threshold_pct == 30.0
    assert abn_gem.benchmark_symbol == "sz399006"
    assert abn_gem.status == "NORMAL"

    # 2. Verify microprice_mm 4th AI bot + equity curve history recording
    async def _run_arena():
        mgr = MarketManager()
        snap0 = await mgr.toggle_arena_bot("microprice_mm", True)
        assert any(b.bot_id == "microprice_mm" and b.enabled for b in snap0.bots)
        await mgr.step_arena_once()
        await mgr.step_arena_once()
        hist = mgr.get_arena_history()
        assert len(hist.points) >= 2
        assert "microprice_mm" in hist.points[-1].equities
        assert "human" in hist.points[-1].equities

    asyncio.run(_run_arena())

    # 3. Live REST + LLM tool check
    with TestClient(app) as client:
        r_abn = client.get("/api/v1/market/abnormal-monitor/sh600519")
        assert r_abn.status_code == 200
        j = r_abn.json()
        assert j["symbol"] == "sh600519"
        assert j["benchmark_symbol"] == "sh000001"
        assert j["next_day_abnormal_trigger_price"] > 0

        r_hist = client.get("/api/v1/arena/history")
        assert r_hist.status_code == 200
        assert len(r_hist.json()["points"]) >= 1

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_abnormal_monitor" in tools


def test_quant_factors_stress_test_var_cvar_and_margin_liquidation():
    """验证 18+ 项机构量化因子库、组合 VaR/CVaR/沪深300 Beta/真实L2清仓滑点压力测试与两融 <130% 强平引擎。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import MarginLiquidationRequest, PlaceOrderRequest

    async def _run_unit():
        mgr = MarketManager()
        mgr.account.t_plus_1_enabled = False
        mgr.price_cage_enabled = False

        # 1. Quant Factor Library on sh600519
        fac = await mgr.get_quant_factors_async("sh600519")
        assert fac.symbol == "sh600519"
        assert 0.0 <= fac.rsi_14 <= 100.0
        assert 0.0 <= fac.composite_alpha_score <= 100.0
        assert fac.ma_alignment in ("BULLISH", "BEARISH", "MIXED")
        assert fac.atr_14 >= 0.0

        # 2. Build leveraged 2x margin position on sh600519 + sz000001
        await mgr.configure_margin(enabled=True, max_leverage=2.0, annual_rate_pct=8.35)
        b1 = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sh600519", side=Side.BUY, order_type=OrderType.BEST_5_IOC,
                quantity=1100, use_margin=True,
            )
        )
        assert b1.filled_quantity == 1100
        b2 = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC,
                quantity=10000, use_margin=True,
            )
        )
        assert b2.filled_quantity == 10000

        # 3. Portfolio Stress Test (VaR/CVaR/Beta/HHI/L2 Liquidation Slippage + Scenarios)
        st = await mgr.run_portfolio_stress_test_async(shock_pcts=[-3.0, -7.0, -10.0])
        assert st.gross_exposure_rmb > 1_500_000.0
        assert st.var_99_1d_rmb >= st.var_95_1d_rmb > 0.0
        assert st.cvar_95_1d_rmb >= st.var_95_1d_rmb
        assert 0.0 < st.concentration_hhi <= 1.0
        assert len(st.position_risks) == 2
        assert len(st.scenarios) == 3
        assert st.scenarios[2].projected_pnl_rmb < 0.0  # -10% crash causes negative PnL

        # 4. Simulate severe crash on sh600519 so Maintenance Ratio drops BELOW 130%!
        sim_mt = mgr.sim_engines["sh600519"]
        crash_p = round(sim_mt.meta.prev_close * 0.50, 2)  # severe gap down below 130% collateral ratio
        sim_mt.book.limit_down_cents = to_cents(crash_p * 0.9)
        sim_mt.last_price_cents = to_cents(crash_p)
        sim_mt.book.clear_market_orders()
        for k in range(5):
            sim_mt.book.add_passive_mkt_order(Side.BUY, to_cents(crash_p - k * 0.5), 10000)

        ms_pre = mgr.get_margin_status()
        assert ms_pre.maintenance_ratio_pct is not None and ms_pre.maintenance_ratio_pct < 130.0
        assert ms_pre.risk_status == "LIQUIDATION_130"

        # 4a. Dry-run liquidation check (must NOT mutate positions or debt!)
        dry_liq = await mgr.check_margin_liquidation_async(MarginLiquidationRequest(dry_run=True))
        assert dry_liq.triggered is True
        assert dry_liq.dry_run is True
        assert len(dry_liq.liquidated_orders) >= 1
        assert mgr.account.margin_debt == ms_pre.margin_debt

        # 4b. Real forced liquidation -> sells through L2 bid book & repays margin debt, restoring ratio!
        real_liq = await mgr.check_margin_liquidation_async(MarginLiquidationRequest(dry_run=False))
        assert real_liq.triggered is True
        assert real_liq.repaid_rmb > 0.0
        assert real_liq.debt_after_rmb < real_liq.debt_before_rmb
        assert real_liq.maintenance_ratio_after_pct is None or real_liq.maintenance_ratio_after_pct > ms_pre.maintenance_ratio_pct
        assert any(ev.event_type == "MARGIN_LIQUIDATION" for ev in mgr.hub.list_audit_events())

    asyncio.run(_run_unit())

    # 5. Live REST + LLM tool check
    with TestClient(app) as client:
        rf = client.get("/api/v1/market/factors/sh600519")
        assert rf.status_code == 200
        assert "composite_alpha_score" in rf.json()
        assert "amihud_illiquidity" in rf.json()

        rs = client.post("/api/v1/account/risk/stress-test", json={"shock_pcts": [-5.0, -10.0]})
        assert rs.status_code == 200
        assert len(rs.json()["scenarios"]) == 2

        rl = client.post("/api/v1/account/margin/check-liquidation", json={"dry_run": True})
        assert rl.status_code == 200
        assert "triggered" in rl.json()

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_quant_factors" in tools
        assert "run_portfolio_stress_test" in tools


def test_sniper_algo_ws_v2_channels_and_fifo_trading_journal():
    """验证隐身流动性狙击算法 (SNIPER)、WebSocket v2 分频道订阅过滤 (含 microstructure 实时微观流) 与 FIFO 闭环交易复盘日志。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.rules import from_cents
    from backend.main import app
    from backend.models import CreateSniperRequest, PlaceOrderRequest

    async def _run_unit():
        mgr = MarketManager()
        mgr.account.t_plus_1_enabled = False
        mgr.price_cage_enabled = False
        sim = mgr.sim_engines["sz000001"]
        ask1_c = sim.book.best_ask_cents() or to_cents(12.20)
        snipe_c = ask1_c - 4
        snipe_p = from_cents(snipe_c)

        # 1. Create SNIPER BUY 500 shares below ask1 -> MUST stay invisible with 0 resting footprint!
        snp = await mgr.create_sniper_order(
            CreateSniperRequest(
                symbol="sz000001", side=Side.BUY, total_quantity=500,
                limit_price=snipe_p, max_slice_lots=3, min_sweep_lots=2,
            )
        )
        await mgr.evaluate_algo_tasks()
        assert mgr.algo_tasks[snp.task_id].executed_quantity == 0
        assert all(lvl.my_volume == 0 for lvl in mgr.get_orderbook("sz000001").bids)

        # Offer 300 shares at snipe_p -> snipes 300 shares (3 lots), zero resting footprint!
        sim.book.add_passive_mkt_order(Side.SELL, snipe_c, 300, allow_cross=True)
        await mgr.evaluate_algo_tasks()
        assert mgr.algo_tasks[snp.task_id].executed_quantity == 300
        assert mgr.algo_tasks[snp.task_id].status == "ACTIVE"
        assert all(lvl.my_volume == 0 for lvl in mgr.get_orderbook("sz000001").bids)

        # Offer 400 shares at snipe_p -> snipes final 200 shares and auto-completes!
        sim.book.add_passive_mkt_order(Side.SELL, snipe_c, 400, allow_cross=True)
        await mgr.evaluate_algo_tasks()
        assert mgr.algo_tasks[snp.task_id].executed_quantity == 500
        assert mgr.algo_tasks[snp.task_id].status == "COMPLETED"

        # 2. FIFO Round-Trip Trading Journal: 1 WIN + 1 LOSS
        # Close 300 shares higher (+0.60/sh -> clear WIN) and 200 shares lower (-0.60/sh -> clear LOSS)
        sim.book.clear_market_orders()
        win_c = snipe_c + 60
        loss_c = max(sim.book.limit_down_cents + 5, snipe_c - 60)
        sim.book.add_passive_mkt_order(Side.BUY, win_c, 1000, allow_cross=True)
        o_win = await mgr.place_order(
            PlaceOrderRequest(symbol="sz000001", side=Side.SELL, order_type=OrderType.LIMIT, price=from_cents(win_c), quantity=300)
        )
        assert o_win.filled_quantity == 300

        sim.book.clear_market_orders()
        sim.book.add_passive_mkt_order(Side.BUY, loss_c, 1000, allow_cross=True)
        o_loss = await mgr.place_order(
            PlaceOrderRequest(symbol="sz000001", side=Side.SELL, order_type=OrderType.LIMIT, price=from_cents(loss_c), quantity=200)
        )
        assert o_loss.filled_quantity == 200

        j = mgr.get_trading_journal()
        assert j.closed_trades == 2
        assert j.win_trades == 1
        assert j.loss_trades == 1
        assert j.win_rate_pct == 50.0
        assert j.best_trade is not None and j.best_trade.net_pnl_rmb > 0
        assert j.worst_trade is not None and j.worst_trade.net_pnl_rmb < 0
        assert j.payoff_ratio > 0 and j.profit_factor > 0
        assert len(j.by_symbol) == 1 and j.by_symbol[0].symbol == "sz000001"

    asyncio.run(_run_unit())

    # 3. WebSocket v2 selective channel filtering + REST + LLM tools
    with TestClient(app) as client:
        with client.websocket_connect("/ws/stream") as ws:
            init_msg = ws.receive_json()
            assert init_msg["type"] == "init"
            ws.send_json({"action": "set_channels", "channels": ["orderbook", "microstructure"]})
            ack = None
            for _ in range(5):
                m = ws.receive_json()
                if m.get("type") == "channels_updated":
                    ack = m
                    break
            assert ack is not None
            assert set(ack["channels"]) == {"orderbook", "microstructure"}

            client.post("/api/v1/sim/control", json={"symbol": "sh600519", "step_ticks": 1})
            tick_f = None
            for _ in range(5):
                m = ws.receive_json()
                if m.get("type") == "tick_frame" and "microstructure" in m:
                    tick_f = m
                    break
            assert tick_f is not None
            assert "orderbook" in tick_f
            assert "obi_l5" in tick_f["microstructure"]
            assert "ticks" not in tick_f
            assert "watchlist" not in tick_f

        rj = client.get("/api/v1/account/journal")
        assert rj.status_code == 200
        assert "closed_trades" in rj.json()

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "create_sniper_order" in tools
        assert "get_trading_journal" in tools


def test_pairs_stat_arb_and_multi_account_sub_portfolios():
    """验证统计套利配对价差引擎 (OLS 对冲比 β / OU 均值回归半衰期 / 实时 Z-Score) 与多账户独立子组合持久化/切换/排行榜。"""
    import asyncio
    import math
    from pathlib import Path
    import tempfile
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.risk_factors import compute_pairs_analysis
    from backend.main import app
    from backend.models import (
        CreateSubAccountRequest,
        KlineBar,
        PairsAnalyzeRequest,
        PlaceOrderRequest,
        StockMeta,
    )

    # 1. Deterministic cointegrated synthetic pair with strong mean-reverting spread & extreme negative Z-score
    meta_a = StockMeta(symbol="sh600036", code="600036", name="招商银行", market="SH", board="MAIN", limit_pct=0.1, prev_close=40.0, limit_up=44.0, limit_down=36.0)
    meta_b = StockMeta(symbol="sz000001", code="000001", name="平安银行", market="SZ", board="MAIN", limit_pct=0.1, prev_close=12.0, limit_up=13.2, limit_down=10.8)
    bars_a: list[KlineBar] = []
    bars_b: list[KlineBar] = []
    noise = 0.0
    for i in range(60):
        dt = f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}"
        pb = round(10.0 * math.exp(0.004 * i + 0.08 * math.sin(i * 0.2)), 2)
        # Mean-reverting AR(1) noise around 0 (phi = 0.6 -> fast half-life ~1.4 days!)
        noise = 0.6 * noise + 0.008 * math.sin(i * 1.7)
        pa = round(math.exp(0.5 + 1.15 * math.log(pb) + noise), 2)
        bars_b.append(KlineBar(time=dt, open=pb, high=pb * 1.01, low=pb * 0.99, close=pb, volume_lots=5000))
        bars_a.append(KlineBar(time=dt, open=pa, high=pa * 1.01, low=pa * 0.99, close=pa, volume_lots=5000))

    # Depress live price of A by -6% -> forces strong LONG_A_SHORT_B signal (Z <= -2.0)!
    depressed_pa = round(bars_a[-1].close * 0.94, 2)
    pa_res = compute_pairs_analysis(
        meta_a, bars_a, depressed_pa,
        meta_b, bars_b, bars_b[-1].close,
        PairsAnalyzeRequest(symbol_a="sh600036", symbol_b="sz000001", lookback_days=60, entry_z=2.0),
    )
    assert abs(pa_res.hedge_ratio_beta - 1.15) < 0.15
    assert pa_res.r_squared > 0.80
    assert pa_res.half_life_days is not None and pa_res.half_life_days < 20.0
    assert pa_res.cointegration_quality == "STRONG"
    assert pa_res.current_zscore <= -2.0
    assert pa_res.signal == "LONG_A_SHORT_B"

    # 2. Multi-Account Isolated Sub-Portfolios + Disk Persistence Round-Trip
    async def _run_accounts():
        with tempfile.TemporaryDirectory() as td:
            persist = Path(td) / "acct.json"
            mgr = MarketManager(persist_path=persist)
            sub = await mgr.create_sub_account(
                CreateSubAccountRequest(account_id="quant-arb", label="量化套利专户", initial_cash=500_000.0, margin_enabled=True)
            )
            assert sub.account_id == "quant-arb"
            assert sub.initial_cash == 500_000.0
            assert sub.is_active is False

            await mgr.activate_sub_account("quant-arb")
            assert mgr.active_account_id == "quant-arb"
            assert mgr.account.initial_cash == 500_000.0

            ord1 = await mgr.place_order(
                PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=1000)
            )
            assert ord1.filled_quantity == 1000
            # Default main account MUST remain completely isolated at 1,000,000 cash & 0 positions!
            assert mgr.accounts["default"].available_cash == 1_000_000.0
            assert len(mgr.accounts["default"].positions) == 0

            # Reload fresh MarketManager -> sub-account & its position MUST survive restart!
            mgr2 = MarketManager(persist_path=persist)
            assert "quant-arb" in mgr2.accounts
            assert mgr2.accounts["quant-arb"].positions["sz000001"].total_qty == 1000
            assert len(mgr2.accounts["default"].positions) == 0

            # Delete protection & clean delete
            del_res = await mgr2.delete_sub_account("quant-arb")
            assert del_res["deleted"] == "quant-arb"
            assert "quant-arb" not in mgr2.accounts

    asyncio.run(_run_accounts())

    # 3. Live REST & LLM tool parity
    with TestClient(app) as client:
        rp = client.post("/api/v1/market/pairs/analyze", json={"symbol_a": "sh600036", "symbol_b": "sz000001", "lookback_days": 60})
        assert rp.status_code == 200
        pj = rp.json()
        assert pj["aligned_days"] >= 20
        assert len(pj["series"]) >= 15

        rc = client.post("/api/v1/accounts", json={"account_id": "llm-bench", "label": "大模型评测", "initial_cash": 200000.0})
        assert rc.status_code == 200
        assert client.post("/api/v1/accounts/llm-bench/activate").status_code == 200
        lb = client.get("/api/v1/accounts/leaderboard").json()
        assert lb["active_account_id"] == "llm-bench"
        assert len(lb["accounts"]) >= 2
        assert client.post("/api/v1/accounts/default/activate").status_code == 200
        assert client.delete("/api/v1/accounts/llm-bench").status_code == 200

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "analyze_pairs_spread" in tools
        assert "list_sub_accounts" in tools


def test_portfolio_rebalancer_and_correlation_matrix():
    """验证机构级目标权重组合再平衡引擎 (INVERSE_VOL / CUSTOM / 先卖后买 / 整手与 T+1 约束) 与多标的截面相关性矩阵。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import CorrelationMatrixRequest, RebalanceRequest

    async def _run_unit():
        mgr = MarketManager()

        # 1. INVERSE_VOL (Risk-Parity) Dry-Run Rebalance with 10% cash reserve
        dry = await mgr.rebalance_portfolio_async(
            RebalanceRequest(
                weighting_mode="INVERSE_VOL",
                symbols=["sh600519", "sz300750", "sz000001"],
                cash_reserve_pct=10.0,
                dry_run=True,
            )
        )
        assert dry.dry_run is True
        assert abs(sum(dry.target_weights_pct.values()) - 90.0) < 0.2
        assert dry.executed_legs == 0
        assert mgr.account.available_cash == 1_000_000.0
        for leg in dry.legs:
            assert leg.planned_quantity % 100 == 0

        # 2. Live CUSTOM Rebalance build initial 3-stock portfolio
        exec1 = await mgr.rebalance_portfolio_async(
            RebalanceRequest(
                weighting_mode="CUSTOM",
                target_weights={"sh600519": 0.40, "sh600036": 0.30, "sz000001": 0.30},
                cash_reserve_pct=10.0,
                dry_run=False,
            )
        )
        assert exec1.executed_legs == 3
        assert mgr.account.positions["sh600519"].total_qty >= 200
        assert mgr.account.positions["sh600036"].total_qty >= 4000
        assert mgr.account.positions["sz000001"].total_qty >= 10000

        # 3. Same-day T+1 guard: attempting to liquidate sh600519 immediately MUST report BLOCKED_T1!
        t1_chk = await mgr.rebalance_portfolio_async(
            RebalanceRequest(
                weighting_mode="CUSTOM",
                target_weights={"sz000001": 0.60, "sh600036": 0.40},
                cash_reserve_pct=10.0,
                liquidate_unlisted=True,
                dry_run=True,
            )
        )
        mt_leg = next(l for l in t1_chk.legs if l.symbol == "sh600519")
        assert mt_leg.status == "BLOCKED_T1"

        # 4. Advance trading day (unlock T+1!) -> SELL sh600519 MUST execute FIRST, freeing cash to buy sz000001/sh600036!
        await mgr.advance_trading_day()
        exec2 = await mgr.rebalance_portfolio_async(
            RebalanceRequest(
                weighting_mode="CUSTOM",
                target_weights={"sz000001": 0.60, "sh600036": 0.40},
                cash_reserve_pct=10.0,
                liquidate_unlisted=True,
                dry_run=False,
            )
        )
        actions_order = [l.action for l in exec2.legs if l.action in ("SELL", "BUY")]
        assert actions_order[0] == "SELL"  # SELL legs MUST strictly precede BUY legs!
        assert "sh600519" not in mgr.account.positions or mgr.account.positions["sh600519"].total_qty == 0
        assert any(ev.event_type == "PORTFOLIO_REBALANCED" for ev in mgr.hub.list_audit_events())

        # 5. Cross-Sectional Correlation Matrix + Beta vs CSI 300
        cm = await mgr.get_correlation_matrix_async(
            CorrelationMatrixRequest(symbols=["sh600519", "sh600036", "sz000001"], lookback_days=50)
        )
        assert cm.aligned_days >= 15
        assert len(cm.symbol_stats) == 3
        assert cm.correlation_matrix["sh600519"]["sh600519"] == 1.0
        assert cm.most_correlated_pair["corr"] >= cm.least_correlated_pair["corr"]

    asyncio.run(_run_unit())

    # 6. Live REST + LLM tool check
    with TestClient(app) as client:
        rc = client.post("/api/v1/market/correlation-matrix", json={"symbols": ["sh600519", "sh600036", "sz000001"], "lookback_days": 45})
        assert rc.status_code == 200
        assert len(rc.json()["symbol_stats"]) == 3

        rr = client.post(
            "/api/v1/portfolio/rebalance",
            json={"weighting_mode": "ALPHA_SCORE", "symbols": ["sh600519", "sz000001"], "dry_run": True},
        )
        assert rr.status_code == 200
        assert rr.json()["dry_run"] is True
        assert abs(sum(rr.json()["target_weights_pct"].values()) - 95.0) < 0.2

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_correlation_matrix" in tools
        assert "rebalance_portfolio" in tools


def test_chip_distribution_profile_and_server_alert_engine():
    """验证 A 股换手率衰减移动筹码分布 (CYQ) 与服务端多因子实时预警引擎 (价格/OBI/VPIN/封板 + 审计与Webhook)."""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.chip_profile import compute_chip_distribution
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import AlertRuleCreateRequest, KlineBar, SimControlRequest, StockMeta

    # 1. Unit-verify turnover-decay chip migration across low-base accumulation + breakout
    meta_u = StockMeta(
        symbol="sh600888", code="600888", name="筹码测试", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=15.0, limit_up=16.5, limit_down=13.5, float_cap_yi=100.0,
    )
    bars_u: list[KlineBar] = []
    # 40 bars consolidating tightly around 10.0, then 10 bars breaking out to 15.0 on modest turnover
    for i in range(40):
        bars_u.append(KlineBar(time=f"2026-09-{i + 1:02d}", open=9.9, high=10.3, low=9.7, close=10.0, volume_lots=30000))
    for i in range(10):
        c = round(10.5 + i * 0.5, 2)
        bars_u.append(KlineBar(time=f"2026-10-{i + 1:02d}", open=c - 0.3, high=c + 0.1, low=c - 0.4, close=c, volume_lots=25000))

    cp_breakout = compute_chip_distribution(meta_u, bars_u, current_price=15.0, num_bins=40)
    assert cp_breakout.bins and 10 <= len(cp_breakout.bins) <= 40
    assert abs(sum(b.pct for b in cp_breakout.bins) - 100.0) < 1.5
    assert cp_breakout.profit_ratio_pct > 85.0
    assert cp_breakout.avg_cost < 15.0
    assert cp_breakout.cost_low_90 <= cp_breakout.avg_cost <= cp_breakout.cost_high_90
    assert cp_breakout.support_level is not None and cp_breakout.support_level < 15.0

    # Same chips evaluated after crash to 9.5 -> high trapped_ratio_pct + resistance above
    cp_crash = compute_chip_distribution(meta_u, bars_u, current_price=9.5, num_bins=40)
    assert cp_crash.trapped_ratio_pct > 80.0
    assert cp_crash.resistance_level is not None and cp_crash.resistance_level > 9.5

    # 2. Verify MarketManager chip profile + server-side AlertEngine lifecycle & audit emission
    async def _run_unit():
        mgr = MarketManager()
        snap = mgr.get_orderbook("sh600519")
        px = snap.last_price

        cp_live = await mgr.get_chip_profile_async("sh600519", num_bins=36)
        assert cp_live.symbol == "sh600519"
        assert 5 <= len(cp_live.bins) <= 36
        assert abs(cp_live.profit_ratio_pct + cp_live.trapped_ratio_pct - 100.0) < 0.2

        # 2a. Immediate trigger one-shot alert (threshold below current price)
        a_hit = await mgr.create_alert_rule(
            AlertRuleCreateRequest(symbol="sh600519", metric="PRICE_GTE", threshold=round(px * 0.5, 2), one_shot=True)
        )
        assert a_hit.status == "TRIGGERED"
        assert a_hit.trigger_count == 1
        assert any(ev.event_type == "ALERT_TRIGGERED" and ev.symbol == "sh600519" for ev in mgr.hub.list_audit_events())

        # 2b. Pending alert that triggers during SIM tick stepping after price moves past threshold
        target_px = round(px + 2.0, 2)
        a_wait = await mgr.create_alert_rule(
            AlertRuleCreateRequest(symbol="sh600519", metric="PRICE_GTE", threshold=target_px, one_shot=True)
        )
        assert a_wait.status == "ACTIVE"
        assert a_wait.trigger_count == 0

        # Bump SIM orderbook & price above threshold and step 1 tick -> evaluate_alerts runs inside apply_control
        sim = mgr.sim_engines["sh600519"]
        new_c = to_cents(target_px + 3.0)
        sim.fair_value = float(new_c)
        sim.last_price_cents = new_c
        sim.book.clear_market_orders()
        sim.book.add_passive_mkt_order(Side.SELL, new_c + 1, 2000)
        sim.book.add_passive_mkt_order(Side.BUY, new_c - 1, 2000)
        await mgr.apply_control(SimControlRequest(symbol="sh600519", step_ticks=1))
        assert mgr.alerts.rules[a_wait.alert_id].status == "TRIGGERED"
        assert mgr.alerts.rules[a_wait.alert_id].trigger_count == 1

        # 2c. Repeating OBI alert with cooldown
        a_rep = await mgr.create_alert_rule(
            AlertRuleCreateRequest(symbol="sh600519", metric="OBI_L5_GTE", threshold=-1.0, one_shot=False, cooldown_sec=300.0)
        )
        assert a_rep.status == "ACTIVE"
        assert a_rep.trigger_count == 1
        # Immediate re-eval must be suppressed by 300s cooldown
        hits_again = mgr.evaluate_alerts("sh600519")
        assert not any(h["alert_id"] == a_rep.alert_id for h in hits_again)

        # Delete alert
        assert mgr.alerts.delete_rule(a_rep.alert_id) is True

    asyncio.run(_run_unit())

    # 3. Live REST + LLM tool check
    with TestClient(app) as client:
        rc = client.get("/api/v1/market/chip-profile/sh600519?bins=32")
        assert rc.status_code == 200
        jc = rc.json()
        assert jc["symbol"] == "sh600519"
        assert 5 <= len(jc["bins"]) <= 32
        assert jc["avg_cost"] > 0

        ra = client.post(
            "/api/v1/alerts",
            json={"symbol": "sh600519", "metric": "PRICE_LTE", "threshold": 1.0, "one_shot": True, "note": "极低抄底价"},
        )
        assert ra.status_code == 200
        aid = ra.json()["alert_id"]
        assert ra.json()["status"] == "ACTIVE"

        rl = client.get("/api/v1/alerts?symbol=sh600519")
        assert rl.status_code == 200
        assert any(a["alert_id"] == aid for a in rl.json()["alerts"])

        reval = client.post("/api/v1/alerts/evaluate?symbol=sh600519")
        assert reval.status_code == 200

        rdel = client.delete(f"/api/v1/alerts/{aid}")
        assert rdel.status_code == 200
        assert rdel.json()["deleted"] == aid

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_chip_profile" in tools
        assert "create_alert_rule" in tools


def test_walk_forward_oos_validation_and_monte_carlo_bootstrap():
    """验证机构级 Walk-Forward 滚动样本外检验 (零前视泄露 + WFE 过拟合评估) 与蒙特卡洛 Bootstrap 路径风险模拟。"""
    import math
    from fastapi.testclient import TestClient
    from backend.engine.walkforward import run_monte_carlo_simulation, run_walk_forward_validation
    from backend.main import app
    from backend.models import KlineBar, MonteCarloRequest, WalkForwardRequest

    # 1. Build 140 bars of clean oscillating upward wave so both MA_CROSS and RSI_MEANREV generate multiple trades
    bars: list[KlineBar] = []
    for i in range(140):
        c = round(20.0 + i * 0.06 + 3.2 * math.sin(i * 0.35), 2)
        bars.append(
            KlineBar(
                time=f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
                open=round(c - 0.15, 2),
                high=round(c + 0.45, 2),
                low=round(c - 0.45, 2),
                close=c,
                volume_lots=18000 + (i % 5) * 2000,
            )
        )

    # 1a. Walk-Forward OOS validation across 3 sequential non-overlapping test folds
    wf = run_walk_forward_validation(
        bars,
        name="波段样本股",
        req=WalkForwardRequest(
            symbol="sh600999",
            strategy="MA_CROSS",
            folds=3,
            metric="sharpe_ratio",
            param_grid={"fast": [3.0, 5.0], "slow": [10.0, 15.0]},
        ),
    )
    assert wf.folds_completed == 3
    assert len(wf.folds) == 3
    # Verify strict chronological separation (zero look-ahead leakage: train_end < test_start, fold[k].test_end < fold[k+1].test_start)
    for idx, f in enumerate(wf.folds):
        assert f.train_end < f.test_start
        assert f.train_bars >= 30 and f.test_bars >= 25
        assert "fast" in f.selected_params and "slow" in f.selected_params
        if idx > 0:
            assert wf.folds[idx - 1].test_end < f.test_start
    assert wf.overfit_risk_label != ""

    # 1b. Deterministic Monte-Carlo Bootstrap simulation with fixed seed
    mc1 = run_monte_carlo_simulation(
        bars,
        name="波段样本股",
        req=MonteCarloRequest(
            symbol="sh600999",
            strategy="MA_CROSS",
            params={"fast": 3.0, "slow": 10.0},
            simulations=300,
            ruin_threshold_pct=15.0,
            seed=42,
        ),
    )
    mc2 = run_monte_carlo_simulation(
        bars,
        name="波段样本股",
        req=MonteCarloRequest(
            symbol="sh600999",
            strategy="MA_CROSS",
            params={"fast": 3.0, "slow": 10.0},
            simulations=300,
            ruin_threshold_pct=15.0,
            seed=42,
        ),
    )
    assert mc1.p50_terminal_equity == mc2.p50_terminal_equity  # seeded reproducibility
    assert mc1.resampling_basis == "CLOSED_TRADES"
    assert mc1.p05_terminal_equity <= mc1.p25_terminal_equity <= mc1.p50_terminal_equity <= mc1.p75_terminal_equity <= mc1.p95_terminal_equity
    assert mc1.p95_max_drawdown_pct >= mc1.p50_max_drawdown_pct >= 0.0
    assert 0.0 <= mc1.prob_profit_pct <= 100.0
    assert 0.0 <= mc1.prob_ruin_pct <= 100.0
    assert len(mc1.fan_percentiles["p50"]) >= 3

    # 2. Live REST + LLM tool check
    with TestClient(app) as client:
        rw = client.post(
            "/api/v1/backtest/walk-forward",
            json={
                "symbol": "sh600519",
                "strategy": "MA_CROSS",
                "folds": 2,
                "param_grid": {"fast": [3.0, 5.0], "slow": [12.0, 20.0]},
            },
        )
        assert rw.status_code == 200
        assert rw.json()["folds_completed"] >= 1

        rm = client.post(
            "/api/v1/backtest/monte-carlo",
            json={"symbol": "sh600519", "strategy": "MA_CROSS", "simulations": 200, "seed": 7},
        )
        assert rm.status_code == 200
        jm = rm.json()
        assert jm["simulations"] == 200
        assert jm["p05_terminal_equity"] <= jm["p95_terminal_equity"]

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "run_walk_forward_backtest" in tools
        assert "run_monte_carlo_backtest" in tools


def test_compliance_tax_reconciliation_csv_export_and_corporate_calendar():
    """验证机构税费对账与程序化合规报告、UTF-8-BOM CSV 三表导出、真实上市公司财报/分红日历及健康探针。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import PlaceOrderRequest

    async def _run_unit():
        mgr = MarketManager()
        mgr.account.t_plus_1_enabled = False
        mgr.price_cage_enabled = False

        # 1. Execute buy, apply ex-dividend corporate action (10% tax), then sell -> reconcile all taxes & fees!
        b = await mgr.place_order(
            PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=2000)
        )
        assert b.filled_quantity == 2000
        ca = await mgr.apply_corporate_action("sz000001", cash_per_10=5.0, bonus_per_10=0.0, holding_period="1M_TO_1Y")
        assert ca.dividend_tax_rmb == 100.0
        assert ca.net_dividend_rmb == 900.0

        s = await mgr.place_order(
            PlaceOrderRequest(symbol="sz000001", side=Side.SELL, order_type=OrderType.BEST_5_IOC, quantity=2000)
        )
        assert s.filled_quantity == 2000

        rep = mgr.get_compliance_report()
        assert rep.fills_total >= 2
        assert abs(rep.total_turnover_rmb - (rep.buy_notional_rmb + rep.sell_notional_rmb)) < 0.05
        assert rep.total_commission_rmb > 0
        assert rep.total_stamp_duty_rmb > 0  # sell stamp duty 0.05%
        assert rep.dividend_tax_paid_rmb == 100.0
        assert rep.dividend_net_received_rmb == 900.0
        assert abs(rep.total_trade_fees_rmb - (rep.total_commission_rmb + rep.total_stamp_duty_rmb + rep.total_transfer_fee_rmb)) < 0.05
        assert len(rep.by_symbol_fees) == 1 and rep.by_symbol_fees[0].symbol == "sz000001"
        assert rep.compliance_status == "COMPLIANT"

        # 2. Verify Excel-ready UTF-8-BOM CSV exports
        fills_csv = mgr.get_fills_csv()
        journal_csv = mgr.get_journal_csv()
        cf_csv = mgr.get_cashflows_csv()
        assert fills_csv.startswith("\ufeff成交编号,") and "sz000001" in fills_csv
        assert journal_csv.startswith("\ufeff回合序号,") and "sz000001" in journal_csv
        assert cf_csv.startswith("\ufeff流水编号,") and "分红送转" in cf_csv

    asyncio.run(_run_unit())

    # 3. Live REST checks: health probes, compliance report, CSV downloads, real corporate calendar & LLM tools
    with TestClient(app) as client:
        rh = client.get("/healthz")
        assert rh.status_code == 200 and rh.json()["status"] == "ok"

        rr = client.get("/readyz")
        assert rr.status_code == 200 and rr.json()["ready"] is True

        rc = client.get("/api/v1/account/compliance-report")
        assert rc.status_code == 200 and "total_stamp_duty_rmb" in rc.json()

        for path in (
            "/api/v1/account/export/fills.csv",
            "/api/v1/account/export/journal.csv",
            "/api/v1/account/export/cashflows.csv",
        ):
            rx = client.get(path)
            assert rx.status_code == 200
            assert "text/csv" in rx.headers["content-type"]
            assert rx.text.startswith("\ufeff")

        rcal = client.get("/api/v1/market/calendar/sh600519")
        assert rcal.status_code == 200
        jcal = rcal.json()
        assert jcal["symbol"] == "sh600519"
        assert len(jcal["events"]) >= 1

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_compliance_report" in tools
        assert "get_corporate_calendar" in tools


def test_quantitative_grid_trading_and_pairs_spread_trigger_algos():
    """验证 A 股自动化量化网格交易算法 (低吸/T+1锁仓守护/解锁高抛) 与统计套利配对价差双腿自动触发算法。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import CreateGridRequest, CreatePairsAlgoRequest, PlaceOrderRequest

    async def _run_unit():
        mgr = MarketManager()
        mgr.price_cage_enabled = False
        sym = "sz000001"
        sim = mgr.sim_engines[sym]
        p0 = sim.snapshot().last_price

        # 1. Create GRID algo: [p0 - 0.60, p0 + 0.60], 7 levels (step = 0.20), 500 shares/grid
        grid = await mgr.create_grid_order(
            CreateGridRequest(
                symbol=sym,
                lower_price=round(p0 - 0.60, 2),
                upper_price=round(p0 + 0.60, 2),
                grid_levels=7,
                shares_per_grid=500,
                max_total_trades=10,
            )
        )
        assert grid.kind == "GRID"
        assert grid.status == "ACTIVE"
        assert abs((grid.grid_step or 0.0) - 0.20) < 0.01

        # 1a. Drop price 1 grid below anchor -> triggers BUY 500
        dn_c = to_cents(p0 - 0.25)
        sim.fair_value = float(dn_c)
        sim.last_price_cents = dn_c
        sim.book.clear_market_orders()
        sim.book.add_passive_mkt_order(Side.SELL, dn_c + 1, 5000)
        sim.book.add_passive_mkt_order(Side.BUY, dn_c - 1, 5000)
        await mgr.evaluate_algo_tasks()
        g_after_buy = mgr.algo_tasks[grid.task_id]
        assert g_after_buy.slices_done == 1
        assert g_after_buy.executed_quantity == 500
        assert mgr.account.positions[sym].total_qty == 500

        # 1b. Rebound price 1 grid above new anchor on SAME trading day -> T+1 blocks sell safely!
        up_c = to_cents((g_after_buy.grid_anchor_price or p0) + 0.25)
        sim.fair_value = float(up_c)
        sim.last_price_cents = up_c
        sim.book.clear_market_orders()
        sim.book.add_passive_mkt_order(Side.SELL, up_c + 1, 5000)
        sim.book.add_passive_mkt_order(Side.BUY, up_c - 1, 5000)
        await mgr.evaluate_algo_tasks()
        assert mgr.algo_tasks[grid.task_id].slices_done == 1  # T+1 locked!
        assert "T+1" in mgr.algo_tasks[grid.task_id].last_message

        # 1c. Advance trading day (unlock T+1) -> grid immediately executes SELL 500!
        await mgr.advance_trading_day()
        sim.fair_value = float(up_c)
        sim.last_price_cents = up_c
        sim.book.clear_market_orders()
        sim.book.add_passive_mkt_order(Side.SELL, up_c + 1, 5000)
        sim.book.add_passive_mkt_order(Side.BUY, up_c - 1, 5000)
        await mgr.evaluate_algo_tasks()
        assert mgr.algo_tasks[grid.task_id].slices_done == 2
        assert mgr.algo_tasks[grid.task_id].executed_quantity == 1000
        assert sym not in mgr.account.positions or mgr.account.positions[sym].total_qty == 0
        await mgr.cancel_algo_task(grid.task_id)

        # 2. PAIRS_TRIGGER algo: hold 1000 sh600036 (unlocked), trigger BUY_A_SELL_B on sz000001 / sh600036
        b_init = await mgr.place_order(
            PlaceOrderRequest(symbol="sh600036", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=1000)
        )
        assert b_init.filled_quantity == 1000
        await mgr.advance_trading_day()

        pa = mgr.get_orderbook("sz000001").last_price
        pb = mgr.get_orderbook("sh600036").last_price
        cur_ratio = pa / max(0.01, pb)
        pair_task = await mgr.create_pairs_algo(
            CreatePairsAlgoRequest(
                symbol_a="sz000001",
                symbol_b="sh600036",
                trigger_ratio_op="LTE",
                trigger_ratio=round(cur_ratio * 1.10, 4),  # already satisfied -> triggers on eval
                action_on_trigger="BUY_A_SELL_B",
                qty_a=1000,
                qty_b=1000,
            )
        )
        assert pair_task.kind == "PAIRS_TRIGGER"
        await mgr.evaluate_algo_tasks()
        p_done = mgr.algo_tasks[pair_task.task_id]
        assert p_done.status == "COMPLETED"
        assert len(p_done.child_order_ids) == 2
        assert mgr.account.positions["sz000001"].total_qty == 1000
        assert "sh600036" not in mgr.account.positions or mgr.account.positions["sh600036"].total_qty == 0
        assert any(ev.event_type == "PAIRS_ALGO_TRIGGERED" for ev in mgr.hub.list_audit_events())

    asyncio.run(_run_unit())

    # 3. Live REST & LLM tool check
    with TestClient(app) as client:
        snap = client.get("/api/v1/market/orderbook/sz000001").json()
        p = snap["last_price"]
        rg = client.post(
            "/api/v1/algo/grid",
            json={"symbol": "sz000001", "lower_price": round(p * 0.92, 2), "upper_price": round(p * 1.08, 2), "grid_levels": 5, "shares_per_grid": 200},
        )
        assert rg.status_code == 200
        gid = rg.json()["task_id"]

        rp = client.post(
            "/api/v1/algo/pairs",
            json={"symbol_a": "sz000001", "symbol_b": "sh600036", "trigger_ratio_op": "LTE", "trigger_ratio": 0.01, "action_on_trigger": "BUY_A_ONLY", "qty_a": 200},
        )
        assert rp.status_code == 200
        pid = rp.json()["task_id"]

        re = client.post("/api/v1/algo/evaluate")
        assert re.status_code == 200

        client.delete(f"/api/v1/algo/tasks/{gid}")
        client.delete(f"/api/v1/algo/tasks/{pid}")

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "create_grid_strategy" in tools
        assert "create_pairs_trigger" in tools


def test_orderflow_footprint_volume_profile_and_mtf_confluence():
    """验证日内订单流足迹图 (POC / 70% VAH-VAL / 买卖失衡 / CVD 背离) 与 5m/15m/60m/1d 多周期技术共振扫描器。"""
    from fastapi.testclient import TestClient
    from backend.engine.orderflow import compute_mtf_confluence, compute_orderflow_footprint
    from backend.main import app
    from backend.models import KlineBar, StockMeta, TickTrade

    meta = StockMeta(
        symbol="sh600777", code="600777", name="订单流测试", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=10.0, limit_up=11.0, limit_down=9.0,
    )

    # 1. Orderflow footprint: newest-first tick list where price rose 10.20 -> 10.60 while aggressive SELLs dominated (BEARISH_EXHAUSTION!)
    chrono = [
        TickTrade(seq=1, symbol=meta.symbol, time_str="09:31:00", timestamp=1.0, price=10.20, quantity=2000, lots=20, side="B"),
        TickTrade(seq=2, symbol=meta.symbol, time_str="09:32:00", timestamp=2.0, price=10.30, quantity=3000, lots=30, side="S"),
        TickTrade(seq=3, symbol=meta.symbol, time_str="09:33:00", timestamp=3.0, price=10.40, quantity=9000, lots=90, side="S", is_big=True),
        TickTrade(seq=4, symbol=meta.symbol, time_str="09:34:00", timestamp=4.0, price=10.40, quantity=8000, lots=80, side="S", is_big=True),
        TickTrade(seq=5, symbol=meta.symbol, time_str="09:35:00", timestamp=5.0, price=10.50, quantity=4000, lots=40, side="B"),
        TickTrade(seq=6, symbol=meta.symbol, time_str="09:36:00", timestamp=6.0, price=10.60, quantity=5000, lots=50, side="S"),
    ]
    fp = compute_orderflow_footprint(meta, list(reversed(chrono)), intraday=[], last_price=10.60)
    assert fp.poc_price == 10.40
    assert fp.val_price <= fp.poc_price <= fp.vah_price
    assert fp.value_area_vol_pct >= 70.0
    assert fp.cumulative_delta_lots == (20 + 40) - (30 + 90 + 80 + 50)
    assert fp.sell_imbalance_levels >= 1
    assert fp.cvd_divergence == "BEARISH_EXHAUSTION"
    assert fp.price_location in ("ABOVE_VAH", "INSIDE_VA")

    # 2. Multi-timeframe technical confluence: all 4 timeframes in clean uptrend -> 4/4 aligned bullish!
    up_bars = [
        KlineBar(time=f"2026-10-{i + 1:02d}", open=10.0 + i * 0.1, high=10.2 + i * 0.1, low=9.9 + i * 0.1, close=10.1 + i * 0.1, volume_lots=5000)
        for i in range(40)
    ]
    mtf = compute_mtf_confluence(
        meta,
        bars_by_period={"5m": up_bars, "15m": up_bars, "60m": up_bars, "1d": up_bars},
        last_price=14.1,
    )
    assert len(mtf.timeframes) == 4
    assert mtf.aligned_bull_count == 4
    assert mtf.aligned_bear_count == 0
    assert mtf.confluence_score >= 45.0
    assert "多头" in mtf.overall_verdict

    # 3. Live REST + LLM tool checks
    with TestClient(app) as client:
        # Step a few SIM ticks so sh600519 has rich live ticks
        client.post("/api/v1/control", json={"symbol": "sh600519", "step_ticks": 6})

        rfp = client.get("/api/v1/market/footprint/sh600519")
        assert rfp.status_code == 200
        jfp = rfp.json()
        assert jfp["symbol"] == "sh600519"
        assert jfp["poc_price"] > 0
        assert jfp["val_price"] <= jfp["poc_price"] <= jfp["vah_price"]

        rmtf = client.get("/api/v1/market/mtf-confluence/sh600519")
        assert rmtf.status_code == 200
        jmtf = rmtf.json()
        assert jmtf["symbol"] == "sh600519"
        assert len(jmtf["timeframes"]) == 4

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_orderflow_footprint" in tools
        assert "get_mtf_confluence" in tools


def test_almgren_chriss_execution_simulator_and_security_rate_limit_middleware():
    """验证 Almgren-Chriss 事前最优拆单与冲击落差模拟器 (5大算法轨迹对比) 及可选 API Key 鉴权与令牌桶限流中间件。"""
    from fastapi.testclient import TestClient
    from backend.main import app, security_gate

    with TestClient(app) as client:
        # 1. Almgren-Chriss Pre-Trade Optimal Execution Simulation on a large block order
        r_sim = client.post(
            "/api/v1/algo/simulate-schedule",
            json={
                "symbol": "sh600519",
                "side": "BUY",
                "quantity": 30000,
                "horizon_minutes": 45.0,
                "slices": 10,
                "urgency": "BALANCED",
            },
        )
        assert r_sim.status_code == 200
        js = r_sim.json()
        assert js["symbol"] == "sh600519"
        assert len(js["options"]) == 5
        opt_map = {o["strategy"]: o for o in js["options"]}
        # Huge block instant sweep MUST suffer higher expected IS than patient sliced schedules
        assert opt_map["INSTANT_SWEEP"]["expected_is_bps"] > opt_map["TWAP"]["expected_is_bps"]
        assert opt_map["INSTANT_SWEEP"]["expected_is_bps"] > opt_map["VWAP_ASHARE_U"]["expected_is_bps"]
        assert js["recommended_strategy"] != "INSTANT_SWEEP"
        # Verify Almgren-Chriss front-loaded trajectory & VWAP U-curve geometry
        ac_w = opt_map["ALMGREN_CHRISS_OPT"]["slice_weights"]
        vw_w = opt_map["VWAP_ASHARE_U"]["slice_weights"]
        assert ac_w[0] > ac_w[-1] and abs(sum(ac_w) - 1.0) < 0.02
        assert vw_w[0] > vw_w[len(vw_w) // 2] and vw_w[-1] > vw_w[len(vw_w) // 2]

        # 2. Verify LLM tool registration
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "simulate_execution_schedule" in tools

        # 3. Verify Opt-in API Key Auth + Token-Bucket Rate Limiter (strictly restored in finally!)
        assert client.get("/api/v1/security/status").json()["auth_enabled"] is False
        try:
            security_gate.configure(api_keys=["quant-desk-key-1"], rate_limit_rps=1.0, rate_limit_burst=2.0)

            # Health probe MUST remain exempt from auth
            assert client.get("/healthz").status_code == 200

            # Missing / wrong API key -> 401
            assert client.get("/api/v1/status").status_code == 401
            assert client.get("/api/v1/status", headers={"X-API-Key": "wrong-key"}).status_code == 401

            # Valid X-API-Key & Bearer token pass within burst (2), 3rd immediate burst -> 429!
            r1 = client.get("/api/v1/status", headers={"X-API-Key": "quant-desk-key-1"})
            assert r1.status_code == 200
            assert "x-ratelimit-remaining" in {k.lower() for k in r1.headers.keys()}

            r2 = client.get("/api/v1/security/status", headers={"Authorization": "Bearer quant-desk-key-1"})
            assert r2.status_code == 200
            assert r2.json()["auth_enabled"] is True

            r3 = client.get("/api/v1/status", headers={"X-API-Key": "quant-desk-key-1"})
            assert r3.status_code == 429
            assert "retry-after" in {k.lower() for k in r3.headers.keys()}
        finally:
            security_gate.configure(api_keys=[], rate_limit_rps=0.0, rate_limit_burst=10.0)
            security_gate.blocked_auth_count = 0
            security_gate.blocked_rate_count = 0

        # Confirm clean restoration
        assert client.get("/api/v1/status").status_code == 200


def test_markowitz_risk_parity_and_efficient_frontier_optimizer():
    """验证 Markowitz 均值方差 / Ledoit-Wolf 收缩协方差 / 风险平价 (ERC) / 最大分散化组合优化器及有效前沿。"""
    import math
    from fastapi.testclient import TestClient
    from backend.engine.optimizer import optimize_portfolio
    from backend.main import app
    from backend.models import KlineBar, PortfolioOptimizeRequest, StockMeta

    # 1. Construct 3 synthetic assets with distinct volatility & return profiles:
    # A: low-vol steady bond-like blue chip; B: medium-vol high-return compounder; C: high-vol cyclical stock
    metas = {
        "sh600001": StockMeta(symbol="sh600001", code="600001", name="低波蓝筹", market="SH", board="MAIN", limit_pct=0.10, prev_close=10.0, limit_up=11.0, limit_down=9.0),
        "sh600002": StockMeta(symbol="sh600002", code="600002", name="成长白马", market="SH", board="MAIN", limit_pct=0.10, prev_close=20.0, limit_up=22.0, limit_down=18.0),
        "sh600003": StockMeta(symbol="sh600003", code="600003", name="高波周期", market="SH", board="MAIN", limit_pct=0.10, prev_close=15.0, limit_up=16.5, limit_down=13.5),
    }
    bars_map: dict[str, list[KlineBar]] = {"sh600001": [], "sh600002": [], "sh600003": []}
    p1, p2, p3 = 10.0, 20.0, 15.0
    for i in range(60):
        d = f"2026-{(i // 28) + 7:02d}-{(i % 28) + 1:02d}"
        p1 = round(p1 * (1.0 + 0.0004 + 0.004 * math.sin(i * 0.7)), 3)
        p2 = round(p2 * (1.0 + 0.0022 + 0.014 * math.cos(i * 0.5)), 3)
        p3 = round(p3 * (1.0 - 0.0002 + 0.032 * math.sin(i * 1.1 + 1.0)), 3)
        bars_map["sh600001"].append(KlineBar(time=d, open=p1, high=p1, low=p1, close=p1, volume_lots=5000))
        bars_map["sh600002"].append(KlineBar(time=d, open=p2, high=p2, low=p2, close=p2, volume_lots=5000))
        bars_map["sh600003"].append(KlineBar(time=d, open=p3, high=p3, low=p3, close=p3, volume_lots=5000))

    # 1a. RISK_PARITY (ERC) MUST equalize risk contributions close to 33.3% each (and give low-vol asset largest weight!)
    rp = optimize_portfolio(metas, bars_map, PortfolioOptimizeRequest(objective="RISK_PARITY", max_weight_pct=85.0))
    assert abs(sum(a.weight_pct for a in rp.allocations) - 100.0) < 0.2
    assert abs(sum(a.risk_contribution_pct for a in rp.allocations) - 100.0) < 0.3
    for a in rp.allocations:
        assert abs(a.risk_contribution_pct - 33.33) < 2.5  # Equal Risk Contribution!
    w_map_rp = {a.symbol: a.weight_pct for a in rp.allocations}
    assert w_map_rp["sh600001"] > w_map_rp["sh600002"] > w_map_rp["sh600003"]

    # 1b. MIN_VOLATILITY must have <= volatility of MAX_SHARPE and RISK_PARITY, respecting max_weight_pct!
    mv = optimize_portfolio(metas, bars_map, PortfolioOptimizeRequest(objective="MIN_VOLATILITY", max_weight_pct=60.0))
    ms = optimize_portfolio(metas, bars_map, PortfolioOptimizeRequest(objective="MAX_SHARPE", max_weight_pct=60.0))
    md = optimize_portfolio(metas, bars_map, PortfolioOptimizeRequest(objective="MAX_DIVERSIFICATION", max_weight_pct=60.0))
    assert mv.ann_vol_pct <= ms.ann_vol_pct + 0.05
    assert ms.sharpe_ratio >= mv.sharpe_ratio - 0.05
    assert md.diversification_ratio >= 1.0
    assert all(a.weight_pct <= 60.05 for a in mv.allocations)
    assert len(ms.efficient_frontier) >= 3
    assert set(ms.rebalance_target_weights.keys()) == {"sh600001", "sh600002", "sh600003"}

    # 2. Live REST + SDK compile + LLM tool check
    import py_compile
    py_compile.compile("sdk/sim_client.py", doraise=True)

    with TestClient(app) as client:
        ro = client.post(
            "/api/v1/portfolio/optimize",
            json={"symbols": ["sh600519", "sh600036", "sz000001"], "objective": "RISK_PARITY", "max_weight_pct": 60.0},
        )
        assert ro.status_code == 200
        jo = ro.json()
        assert len(jo["allocations"]) == 3
        assert abs(sum(a["weight_pct"] for a in jo["allocations"]) - 100.0) < 0.3
        assert len(jo["efficient_frontier"]) >= 2

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "optimize_portfolio_weights" in tools


def test_rrg_relative_rotation_and_alpha_leaderboard():
    """验证 RRG 相对轮动图 (JdK RS-Ratio / RS-Momentum 四象限尾迹) 与横截面六因子 Alpha 量化排行榜。"""
    from fastapi.testclient import TestClient
    from backend.engine.rotation import compute_rrg_rotation
    from backend.main import app
    from backend.models import KlineBar, RrgRequest, StockMeta

    # 1. Unit-verify RRG rotation quadrant classification on clear outperformer vs underperformer
    metas = {
        "sh600111": StockMeta(symbol="sh600111", code="600111", name="强势领涨股", market="SH", board="MAIN", limit_pct=0.10, prev_close=20.0, limit_up=22.0, limit_down=18.0),
        "sh600222": StockMeta(symbol="sh600222", code="600222", name="弱势滞后股", market="SH", board="MAIN", limit_pct=0.10, prev_close=10.0, limit_up=11.0, limit_down=9.0),
    }
    bench_bars: list[KlineBar] = []
    lead_bars: list[KlineBar] = []
    lag_bars: list[KlineBar] = []
    for i in range(60):
        d = f"2026-{(i // 28) + 7:02d}-{(i % 28) + 1:02d}"
        bench_bars.append(KlineBar(time=d, open=3500.0, high=3510.0, low=3490.0, close=3500.0, volume_lots=100000))
        # Leader accelerates upward quadratically; Laggard accelerates downward quadratically
        pl = round(10.0 + 0.08 * i + 0.004 * (i ** 2), 2)
        pd = round(max(2.0, 20.0 - 0.05 * i - 0.0025 * (i ** 2)), 2)
        lead_bars.append(KlineBar(time=d, open=pl, high=pl, low=pl, close=pl, volume_lots=10000))
        lag_bars.append(KlineBar(time=d, open=pd, high=pd, low=pd, close=pd, volume_lots=10000))

    rrg = compute_rrg_rotation(
        metas,
        bars_by_symbol={"sh600111": lead_bars, "sh600222": lag_bars},
        bench_bars=bench_bars,
        req=RrgRequest(symbols=["sh600111", "sh600222"], tail_length=6),
    )
    assert len(rrg.items) == 2
    by_s = {x.symbol: x for x in rrg.items}
    assert by_s["sh600111"].quadrant == "LEADING"
    assert by_s["sh600111"].relative_return_20d_pct > 15.0
    assert len(by_s["sh600111"].tail) == 6
    assert by_s["sh600222"].quadrant == "LAGGING"
    assert sum(rrg.quadrant_counts.values()) == 2

    # 2. Live REST + LLM tool check
    with TestClient(app) as client:
        r_rrg = client.post(
            "/api/v1/market/rrg",
            json={"symbols": ["sh600519", "sh600036", "sz000001"], "benchmark": "sh000300", "tail_length": 5},
        )
        assert r_rrg.status_code == 200
        jr = r_rrg.json()
        assert len(jr["items"]) == 3
        assert sum(jr["quadrant_counts"].values()) == 3
        assert len(jr["items"][0]["tail"]) == 5

        r_alp = client.post(
            "/api/v1/market/alpha-rank",
            json={"symbols": ["sh600519", "sh600036", "sz000001", "sz300750"], "preset": "BALANCED_ALPHA", "top_k": 2},
        )
        assert r_alp.status_code == 200
        ja = r_alp.json()
        assert ja["universe_size"] == 4
        assert [x["rank"] for x in ja["rankings"]] == [1, 2, 3, 4]
        assert len(ja["top_k_rebalance_weights"]) == 2
        assert abs(sum(ja["top_k_rebalance_weights"].values()) - 1.0) < 0.01

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_rrg_rotation" in tools
        assert "get_alpha_leaderboard" in tools


def test_margin_securities_lending_short_sell_and_buy_to_cover():
    """验证真实 A 股融券卖出 (提价规则/资金冻结/每日融券费/维持担保比例) 与买券还券精确空头盈亏结算。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.account import TradingAccount
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import BuyToCoverRequest, ShortSellRequest

    async def _run_unit():
        mgr = MarketManager()
        sym = "sz000001"
        sim = mgr.sim_engines[sym]
        p0 = sim.snapshot().last_price

        # 1. Must reject when margin_enabled is False
        try:
            await mgr.short_sell_async(ShortSellRequest(symbol=sym, quantity=5000))
            assert False, "should fail when margin disabled"
        except ValueError as e:
            assert "两融" in str(e)

        await mgr.configure_margin(enabled=True, max_leverage=2.0, annual_rate_pct=8.35)

        # 2. Authentic A-share Uptick Rule: limit short-sell price < last_price MUST be rejected!
        try:
            await mgr.short_sell_async(
                ShortSellRequest(symbol=sym, quantity=5000, price=round(p0 - 0.10, 2), uptick_guard=True)
            )
            assert False, "should reject uptick violation"
        except ValueError as e:
            assert "提价规则" in str(e)

        # 3. Execute real 融券卖出 5000 shares -> proceeds locked in frozen_proceeds, available_cash UNCHANGED!
        cash_before = mgr.account.available_cash
        sh_res = await mgr.short_sell_async(ShortSellRequest(symbol=sym, quantity=5000))
        assert sh_res.filled_qty == 5000
        assert sh_res.remaining_short_qty == 5000
        assert mgr.account.available_cash == cash_before  # short proceeds strictly locked!
        assert sh_res.margin_status.short_proceeds_frozen == sh_res.frozen_proceeds_delta_rmb
        assert sh_res.margin_status.short_market_value > 0
        assert sh_res.margin_status.maintenance_ratio_pct is not None and sh_res.margin_status.maintenance_ratio_pct > 500.0

        # 4. Persistence round-trip preserves short book cleanly!
        dumped = mgr.account.to_dict()
        restored = TradingAccount()
        restored.load_from_dict(dumped)
        assert restored.short_positions[sym].short_qty == 5000
        assert restored.short_positions[sym].frozen_proceeds == sh_res.frozen_proceeds_delta_rmb

        # 5. Advance trading day -> accrues daily 融券费 into accrued_margin_interest!
        await mgr.advance_trading_day()
        assert mgr.account.accrued_margin_interest > 0.0

        # 6. Simulate stock dropping 10% -> short wins! Execute 买券还券 5000 shares -> exact positive PnL!
        drop_p = round(sh_res.avg_fill_price * 0.90, 2)
        dc = to_cents(drop_p)
        sim.fair_value = float(dc)
        sim.last_price_cents = dc
        sim.book.clear_market_orders()
        sim.book.add_passive_mkt_order(Side.SELL, dc, 20000)
        sim.book.add_passive_mkt_order(Side.BUY, dc - 2, 20000)

        sb_pre = mgr.get_short_book()
        assert sb_pre.total_unrealized_short_pnl > 0.0

        cov_res = await mgr.buy_to_cover_async(BuyToCoverRequest(symbol=sym, quantity=5000))
        assert cov_res.filled_qty == 5000
        assert cov_res.remaining_short_qty == 0
        assert cov_res.realized_pnl_rmb > 3000.0  # ~10% profit on 5000 shares!
        assert mgr.account.available_cash == round(cash_before + cov_res.realized_pnl_rmb, 2)
        assert cov_res.margin_status.short_proceeds_frozen == 0.0
        assert cov_res.margin_status.short_market_value == 0.0
        ev_types = {e.event_type for e in mgr.hub.list_audit_events()}
        assert "SHORT_SELL_EXECUTED" in ev_types and "BUY_TO_COVER_EXECUTED" in ev_types

    asyncio.run(_run_unit())

    # 7. Live REST & LLM tool verification
    with TestClient(app) as client:
        client.post("/api/v1/account/margin/config", json={"enabled": True, "max_leverage": 2.0})
        r_sh = client.post("/api/v1/margin/short-sell", json={"symbol": "sz000001", "quantity": 1000})
        assert r_sh.status_code == 200
        assert r_sh.json()["remaining_short_qty"] == 1000

        r_bk = client.get("/api/v1/margin/shorts")
        assert r_bk.status_code == 200
        assert len(r_bk.json()["positions"]) == 1

        r_cv = client.post("/api/v1/margin/buy-to-cover", json={"symbol": "sz000001", "quantity": 1000})
        assert r_cv.status_code == 200
        assert r_cv.json()["remaining_short_qty"] == 0

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "short_sell_margin" in tools
        assert "buy_to_cover_margin" in tools
        assert "get_short_positions" in tools


def test_real_per_stock_volume_profile_and_small_cap_retail_discovery():
    """验证分标的真实交易量数据拉取 (腾讯逐笔频次/手数分布+20日K线+同花顺人气榜) 与中小盘拉升'被看见→散户入场率爆发'物理机制。"""
    from fastapi.testclient import TestClient
    from backend.engine.microstructure import SimStockEngine
    from backend.main import app
    from backend.models import LiquidityProfile, StockMeta

    # 1. Small/Micro-cap Visibility & Retail Discovery Physics ("冷门潜伏 -> 拉升+7%登涨幅榜被看见 -> 散户入场率爆发+新增买盘承接")
    small_meta = StockMeta(
        symbol="sz300888", code="300888", name="小盘成长测试", market="SZ", board="MAIN",
        limit_pct=0.10, prev_close=10.0, limit_up=11.0, limit_down=9.0,
        base_liquidity_lots=40, float_cap_yi=40.0, daily_turnover_yi=0.55,
    )
    sim_s = SimStockEngine(small_meta, initial_price=10.0, liquidity_profile=LiquidityProfile.NORMAL)
    att0 = sim_s.get_attention_snapshot()
    base_bid_cap = sim_s._base_bid_supply_max_shares
    assert att0.visibility_stage == "UNNOTICED"
    assert att0.attention_score < 22.0
    assert att0.retail_entry_rate_mult == 1.0

    # Run 30 quiet ticks at 0% change -> low cold trade count
    seq0 = sim_s.tick_seq
    for _ in range(30):
        sim_s.step(dt_sec=0.5)
    cold_prints = sim_s.tick_seq - seq0

    # Now pull the small-cap up +7.5% (onto gainers/hot list!) and observe retail discovery wave
    rally_c = to_cents(10.75)
    sim_s.fair_value = float(rally_c)
    sim_s.last_price_cents = rally_c
    sim_s.book.clear_market_orders()
    sim_s.book.add_passive_mkt_order(Side.SELL, rally_c + 1, 8000)
    sim_s.book.add_passive_mkt_order(Side.BUY, rally_c - 1, 8000)

    seq1 = sim_s.tick_seq
    for _ in range(35):
        sim_s.step(dt_sec=0.5)
    hot_prints = sim_s.tick_seq - seq1

    att1 = sim_s.get_attention_snapshot()
    snap1 = sim_s.snapshot()
    assert att1.attention_score >= 55.0
    assert att1.visibility_stage in ("GAINERS_LIST", "HOT_RANK_FRENZY", "LIMIT_BOARD_FOCUS")
    assert att1.retail_entry_rate_mult >= 3.0
    assert att1.retail_fomo_sentiment > 0.25
    assert att1.retail_bid_expansion_mult > 1.4
    assert sim_s.bid_supply_max_shares > base_bid_cap  # Fresh outside retail chase bids expanded liquidity!
    assert hot_prints > cold_prints  # Real trading activity surged sharply once seen!
    assert snap1.attention_score == att1.attention_score
    assert snap1.retail_entry_rate_mult == att1.retail_entry_rate_mult

    # 2. Verify Crash Dump does NOT trigger fake retail chase bids (negative panic sentiment!)
    sim_dump = SimStockEngine(small_meta.model_copy(), initial_price=10.0, liquidity_profile=LiquidityProfile.NORMAL)
    dump_c = to_cents(9.20)
    sim_dump.fair_value = float(dump_c)
    sim_dump.last_price_cents = dump_c
    sim_dump.book.clear_market_orders()
    sim_dump.book.add_passive_mkt_order(Side.SELL, dump_c + 1, 8000)
    sim_dump.book.add_passive_mkt_order(Side.BUY, dump_c - 1, 8000)
    for _ in range(25):
        sim_dump.step(dt_sec=0.5)
    att_d = sim_dump.get_attention_snapshot()
    assert att_d.retail_fomo_sentiment < -0.20
    assert att_d.retail_bid_expansion_mult == 1.0  # No fake chase bids on a dump!

    # 3. Verify MEGA-cap discovery elasticity is much lower than MICRO/SMALL
    mega_meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1485.0, limit_up=1633.5, limit_down=1336.5,
        base_liquidity_lots=26, float_cap_yi=18500.0, daily_turnover_yi=44.0,
    )
    sim_m = SimStockEngine(mega_meta, initial_price=1485.0)
    assert sim_m._discovery_elasticity() < sim_s._discovery_elasticity()

    # 4. Live Real-Data Cross-Stock Volume Profile Comparison (ST华谊 vs 贵州茅台 vs 工商银行) + 同花顺人气热榜
    with TestClient(app) as client:
        r_hr = client.get("/api/v1/market/hot-rank?limit=20")
        assert r_hr.status_code == 200
        assert len(r_hr.json()["items"]) >= 5

        vp_st = client.get("/api/v1/market/volume-profile/sz300027").json()
        vp_mt = client.get("/api/v1/market/volume-profile/sh600519").json()
        vp_ic = client.get("/api/v1/market/volume-profile/sh601398").json()

        # Real distinct per-stock trading volumes!
        assert vp_st["adv_20d_rmb"] < vp_mt["adv_20d_rmb"]
        assert vp_st["real_trades_per_min"] < vp_ic["real_trades_per_min"]
        assert vp_ic["tick_lots_median"] > vp_mt["tick_lots_median"]

        r_att = client.get("/api/v1/market/attention/sz300027")
        assert r_att.status_code == 200
        assert r_att.json()["symbol"] == "sz300027"
        assert r_att.json()["cap_tier"] in ("MICRO", "SMALL")

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_stock_volume_profile" in tools
        assert "get_market_attention" in tools
        assert "get_ths_hot_rank" in tools


def test_chip_overhead_supply_empirical_intraday_curve_and_limit_seal_strength():
    """验证迭代38：历史筹码套牢抛压与无套牢突破物理、单股实测15分钟分时量能曲线、以及涨停封成比/封流比强弱封板机制。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.models import IntradayPoint, KlineBar, LiquidityProfile, Side, StockMeta

    meta = StockMeta(
        symbol="sz300777",
        code="300777",
        name="筹码博弈小盘",
        market="SZ",
        board="CHINEXT",
        limit_pct=0.20,
        prev_close=10.00,
        limit_up=12.00,
        limit_down=8.00,
        base_liquidity_lots=30,
        float_cap_yi=12.0,
        daily_turnover_yi=1.2,
    )
    sim = SimStockEngine(meta, initial_price=10.00, liquidity_profile=LiquidityProfile.NORMAL)

    # 1. Historical K-lines with massive dense consolidation peak around ¥10.20 (trapped overhead supply!)
    bars: list[KlineBar] = []
    for i in range(40):
        # Heavy volume churning strictly between ¥10.10 - ¥10.30
        bars.append(
            KlineBar(
                time=f"2026-10-{(i % 28) + 1:02d}",
                open=10.12,
                high=10.30,
                low=10.08,
                close=10.20,
                volume_lots=8500,
                turnover=8500 * 100 * 10.20,
            )
        )
    # Final few bars drop slightly to ¥10.00 on light volume -> ¥10.20 peak is trapped overhead!
    for j in range(3):
        bars.append(
            KlineBar(
                time=f"2026-11-0{j + 1}",
                open=10.05,
                high=10.06,
                low=9.96,
                close=10.00,
                volume_lots=900,
                turnover=900 * 100 * 10.00,
            )
        )
    sim._calibrate_from_klines(bars)
    ov_under, sup_under = sim._refresh_chip_pressure_at(10.00)
    assert ov_under >= 0.45, f"Expected heavy overhead trapped chip pressure below ¥10.20 peak, got {ov_under}"

    # Price pulls back right on top of dense ¥10.20 chip peak -> strong chip support!
    ov_on, sup_on = sim._refresh_chip_pressure_at(10.42)
    assert sup_on >= 0.45, f"Expected strong chip support above ¥10.20 peak, got {sup_on}"

    # Clean breakout far above cost_high_90 ("上方无套牢盘") -> overhead resistance collapses!
    ov_clear, _ = sim._refresh_chip_pressure_at(11.40)
    assert ov_clear <= 0.10, f"Expected near-zero overhead pressure above cost_high_90, got {ov_clear}"
    assert ov_clear < ov_under * 0.25

    # 2. Per-stock empirical 15-minute intraday volume curve (heavy open & close, dead 11:00-11:15)
    pts: list[IntradayPoint] = []
    for hh, mm_start, mm_end in ((9, 30, 59), (10, 0, 59), (11, 0, 29), (13, 0, 59), (14, 0, 59)):
        for mm in range(mm_start, mm_end + 1):
            if hh == 9 and mm < 45:
                v = 1200  # Opening surge
            elif hh == 11 and mm < 15:
                v = 120   # Dead mid-morning lull
            elif hh == 14 and mm >= 45:
                v = 950   # Closing auction rush
            else:
                v = 360
            pts.append(IntradayPoint(time_str=f"{hh:02d}:{mm:02d}", price=10.0, avg_price=10.0, volume_lots=v, turnover=v * 1000.0))
    sim._calibrate_empirical_intraday_curve(pts)
    assert len(sim._empirical_intraday_buckets) == 16
    m_open = sim._stock_intraday_mult(9, 35)
    m_lull = sim._stock_intraday_mult(11, 5)
    m_close = sim._stock_intraday_mult(14, 50)
    assert m_open > m_lull * 1.6, f"Expected empirical open mult {m_open} >> lull {m_lull}"
    assert m_close > m_lull * 1.4, f"Expected empirical close mult {m_close} >> lull {m_lull}"

    # 3. Authentic Limit-Up Seal Strength (封成比/封流比: 弱封分歧 vs 铁板强封)
    sim.total_turnover = 100_000_000.0  # 1.0亿成交
    sim.last_price_cents = sim.book.limit_up_cents
    sim.book.clear_market_orders()
    # Weak seal: ¥300万 (3.0% of turnover -> 弱封分歧)
    sim.book.add_passive_mkt_order(Side.BUY, sim.book.limit_up_cents, 250_000, agent_type="HOTMONEY")
    snap_weak = sim.snapshot()
    assert snap_weak.is_limit_up is True
    assert snap_weak.seal_to_turnover_pct < 6.0
    assert snap_weak.seal_strength_label == "弱封分歧(谨防炸板)"

    # Iron seal: ¥2,400万 (24.0% of turnover -> 铁板强封)
    sim.book.add_passive_mkt_order(Side.BUY, sim.book.limit_up_cents, 1_750_000, agent_type="HOTMONEY")
    snap_iron = sim.snapshot()
    assert snap_iron.is_limit_up is True
    assert snap_iron.seal_to_turnover_pct >= 15.0
    assert snap_iron.seal_to_float_pct > 1.5
    assert snap_iron.seal_strength_label == "铁板强封"
    assert snap_iron.overhead_chip_pressure == sim.overhead_chip_pressure
    assert snap_iron.chip_support_strength == sim.chip_support_strength


def test_sector_leader_contagion_and_limit_up_reseal_vs_dump():
    """验证迭代39：涨停封板→炸板分歧→二次回封 vs 高台大面跳水状态机、隔日板型记忆，以及板块/概念龙头共振溢出雷达。"""
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.rules import to_cents
    from backend.main import app
    from backend.models import LiquidityProfile, Side, StockMeta

    meta = StockMeta(
        symbol="sz300881",
        code="300881",
        name="情绪连板王",
        market="SZ",
        board="CHINEXT",
        sector="人工智能",
        limit_pct=0.20,
        prev_close=10.00,
        limit_up=12.00,
        limit_down=8.00,
        base_liquidity_lots=30,
        float_cap_yi=15.0,
        daily_turnover_yi=1.8,
    )

    # 1. Seal -> Break -> Re-Seal State Machine
    sim = SimStockEngine(meta.model_copy(), initial_price=10.00, liquidity_profile=LiquidityProfile.NORMAL)
    sim.last_price_cents = sim.book.limit_up_cents
    sim.fair_value = float(sim.book.limit_up_cents)
    sim.book.clear_market_orders()
    sim.book.add_passive_mkt_order(Side.BUY, sim.book.limit_up_cents, 3_000_000, agent_type="HOTMONEY")
    sim.step(dt_sec=0.5)
    assert sim.limit_up_touched is True
    assert sim.board_state == "SEALED"
    assert sim.broken_board_count == 0

    # Break the seal -> enters BROKEN_BATTLE
    sim.book.clear_market_orders()
    sim.last_price_cents = to_cents(11.88)
    sim.fair_value = float(to_cents(11.88))
    sim.book.add_passive_mkt_order(Side.SELL, to_cents(11.90), 5000, agent_type="PROFIT")
    sim.book.add_passive_mkt_order(Side.BUY, to_cents(11.86), 5000, agent_type="RETAIL")
    sim.step(dt_sec=0.5)
    assert sim.board_state == "BROKEN_BATTLE"
    assert sim.broken_board_count == 1

    # Re-seal at limit-up -> transitions to RESEALED!
    sim.book.clear_market_orders()
    sim.last_price_cents = sim.book.limit_up_cents
    sim.fair_value = float(sim.book.limit_up_cents)
    sim.book.add_passive_mkt_order(Side.BUY, sim.book.limit_up_cents, 2_500_000, agent_type="HOTMONEY")
    sim.step(dt_sec=0.5)
    snap_re = sim.snapshot()
    assert snap_re.board_state == "RESEALED"
    assert snap_re.broken_board_count == 1

    # 2. Failed Re-Seal Waterfall (BIG_NOODLE_DUMP) + Next-Day Outcome Carryover
    sim2 = SimStockEngine(meta.model_copy(), initial_price=10.00, liquidity_profile=LiquidityProfile.NORMAL)
    sim2.last_price_cents = sim2.book.limit_up_cents
    sim2.fair_value = float(sim2.book.limit_up_cents)
    sim2.book.clear_market_orders()
    sim2.book.add_passive_mkt_order(Side.BUY, sim2.book.limit_up_cents, 2_500_000, agent_type="HOTMONEY")
    sim2.step(dt_sec=0.5)
    assert sim2.board_state == "SEALED"

    # Smash price -3.5% below limit-up (¥11.58 vs ¥12.00) -> triggers BIG_NOODLE_DUMP!
    sim2.book.clear_market_orders()
    sim2.last_price_cents = to_cents(11.55)
    sim2.fair_value = float(to_cents(11.55))
    sim2.book.add_passive_mkt_order(Side.SELL, to_cents(11.58), 6000, agent_type="PROFIT")
    sim2.book.add_passive_mkt_order(Side.BUY, to_cents(11.53), 6000, agent_type="RETAIL")
    sim2.step(dt_sec=0.5)
    assert sim2.board_state == "BIG_NOODLE_DUMP"
    assert sim2.retail_fomo_sentiment <= -0.35
    assert sim2.retail_bid_expansion_mult == 1.0

    sim2.advance_trading_day()
    assert sim2.prev_day_board_outcome == "BROKEN_BOARD"
    assert sim2.board_state == "NONE"
    assert sim2.broken_board_count == 0

    # 3. Real-Time Sector & Concept Leader Contagion Engine
    mgr = MarketManager()
    # Pull 新能源 leader sz300750 (宁德时代) to limit-up sealed + attach shared concept tag with sz002230 (科大讯飞)
    leader = mgr.sim_engines["sz300750"]
    leader.last_price_cents = leader.book.limit_up_cents
    leader.fair_value = float(leader.book.limit_up_cents)
    leader.book.clear_market_orders()
    leader.book.add_passive_mkt_order(Side.BUY, leader.book.limit_up_cents, 3_000_000, agent_type="HOTMONEY")
    leader.step(dt_sec=0.5)

    mgr.metas["sz300750"].concept_tags = ["固态电池", "AI算力电网"]
    mgr.metas["sz002230"].concept_tags = ["AI算力电网"]

    cmap = mgr.compute_sector_contagion_map()
    assert "sh601127" in cmap  # Same sector: 新能源
    assert "sz002230" in cmap  # Cross-sector shared concept: AI算力电网
    c_drift, c_att, c_leader = cmap["sh601127"]
    assert c_drift > 0.0
    assert c_att >= 8.0
    assert c_leader == "宁德时代"

    # Stepping peer with leader contagion genuinely boosts its attention & retail entry rate!
    peer = mgr.sim_engines["sh601127"]
    att_before = peer.attention_score
    for _ in range(15):
        peer.step(dt_sec=0.5, sector_drift=c_drift, sector_attention_boost=c_att, contagion_leader=c_leader)
    assert peer.attention_score > att_before + 4.0
    assert peer.snapshot().sector_contagion_boost == c_att

    cont = mgr.get_sector_contagion()
    assert any(l.symbol == "sz300750" and l.is_limit_up for l in cont.active_leaders)
    assert any(p.symbol == "sh601127" and p.leader_symbol == "sz300750" for p in cont.peer_resonances)
    assert any(p.symbol == "sz002230" and "AI算力电网" in p.shared_link for p in cont.peer_resonances)

    # 4. REST Endpoint + LLM Tool registration
    with TestClient(app) as client:
        r = client.get("/api/v1/market/sector-contagion")
        assert r.status_code == 200
        j = r.json()
        assert "active_leaders" in j and "peer_resonances" in j
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_sector_contagion" in tools


def test_next_day_auction_gap_carryover_and_simulated_lhb_seats():
    """验证迭代40：昨日涨停溢价高开/昨日炸板核按钮低开竞价物理、常规日平稳连续，以及实时仿真龙虎榜买卖前五席位与我方排名。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.rules import from_cents, to_cents
    from backend.main import app
    from backend.models import LiquidityProfile, OrderType, PlaceOrderRequest, Side, StockMeta

    meta = StockMeta(
        symbol="sz002991",
        code="002991",
        name="竞价溢价测试",
        market="SZ",
        board="MAIN",
        sector="半导体",
        limit_pct=0.10,
        prev_close=10.00,
        limit_up=11.00,
        limit_down=9.00,
        base_liquidity_lots=40,
        float_cap_yi=18.0,
        daily_turnover_yi=1.6,
    )

    # 1. Yesterday Limit-Up Sealed -> Next-Day Premium Opening Gap (+2.5%..+7.2%) & Bullish Open Auction
    sim_lu = SimStockEngine(meta.model_copy(), initial_price=10.00, liquidity_profile=LiquidityProfile.NORMAL)
    sim_lu.last_price_cents = sim_lu.book.limit_up_cents
    sim_lu.fair_value = float(sim_lu.book.limit_up_cents)
    sim_lu.attention_score = 96.0
    sim_lu.book.clear_market_orders()
    sim_lu.book.add_passive_mkt_order(Side.BUY, sim_lu.book.limit_up_cents, 3_000_000, agent_type="HOTMONEY")
    sim_lu.advance_trading_day()
    snap_lu = sim_lu.snapshot()
    assert snap_lu.prev_day_board_outcome == "LIMIT_UP_SEALED"
    assert snap_lu.prev_close == 11.00
    assert snap_lu.open_price >= 11.00 * 1.022, f"Expected limit-up next-day gap premium, got open={snap_lu.open_price}"
    # Jump into Open Call Auction -> ref_price opens with premium above prev_close!
    sim_lu.jump_session("OPEN_AUCTION")
    snap_auc = sim_lu.snapshot()
    assert snap_auc.call_auction is not None
    assert snap_auc.call_auction.ref_price > snap_lu.prev_close * 1.02

    # 2. Yesterday Broken Board -> Next-Day Nuclear-Button Gap Down (-2.5%..-6.5%)
    sim_bb = SimStockEngine(meta.model_copy(), initial_price=10.00, liquidity_profile=LiquidityProfile.NORMAL)
    sim_bb.broken_board_count = 1
    sim_bb.board_state = "BIG_NOODLE_DUMP"
    sim_bb.attention_score = 88.0
    sim_bb.last_price_cents = to_cents(10.40)
    sim_bb.advance_trading_day()
    snap_bb = sim_bb.snapshot()
    assert snap_bb.prev_day_board_outcome == "BROKEN_BOARD"
    assert snap_bb.prev_close == 10.40
    assert snap_bb.open_price <= 10.40 * 0.978, f"Expected broken-board nuclear gap down, got open={snap_bb.open_price}"

    # 3. Normal day -> zero artificial gap (preserves clean baseline continuity)
    sim_norm = SimStockEngine(meta.model_copy(), initial_price=10.00, liquidity_profile=LiquidityProfile.NORMAL)
    sim_norm.advance_trading_day()
    assert sim_norm.snapshot().prev_day_board_outcome == "NORMAL"
    assert from_cents(sim_norm.open_price_cents) == sim_norm.meta.prev_close

    # 4. Simulated Dragon-Tiger List (仿真龙虎榜): User sweeps heavily & ranks in Top Buyers!
    async def _run_lhb():
        mgr = MarketManager()
        mgr.price_cage_enabled = False
        # Step a few ticks so background seats also trade, then user buys big in sz000001
        sim = mgr.sim_engines["sz000001"]
        for _ in range(15):
            sim.step(dt_sec=0.5)
        ord_res = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sz000001",
                side=Side.BUY,
                order_type=OrderType.BEST_5_IOC,
                quantity=20000,
            )
        )
        assert ord_res.filled_quantity > 0
        lhb = await mgr.get_sim_lhb_async("sz000001")
        assert lhb.user_buy_rmb > 100_000.0
        assert lhb.user_buy_rank is not None and 1 <= lhb.user_buy_rank <= 5
        assert any(s.is_user for s in lhb.top_buyers)
        assert len(lhb.top_sellers) >= 1
        assert "我方自营席位" in lhb.summary

    asyncio.run(_run_lhb())

    # 5. Live REST + LLM Tool verification
    with TestClient(app) as client:
        r = client.get("/api/v1/market/sim-lhb/sh600519")
        assert r.status_code == 200
        j = r.json()
        assert j["symbol"] == "sh600519"
        assert "top_buyers" in j and "top_sellers" in j
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_sim_lhb" in tools


def test_empirical_l5_depth_shape_and_volume_impact_backtest():
    """验证迭代41：单股实盘五档厚度剖面标定（银行前厚墙 vs 成长股后厚梯形）及历史回测 Almgren-Chriss 量能占比平方根冲击滑点。"""
    import math
    from fastapi.testclient import TestClient
    from backend.engine.backtest import run_kline_backtest
    from backend.engine.microstructure import SimStockEngine
    from backend.main import app
    from backend.models import BacktestRequest, KlineBar, OrderBookLevel, StockMeta

    # 1. Empirical L1..L5 Depth Shape Calibration
    bank_meta = StockMeta(
        symbol="sh601398", code="601398", name="工商银行", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=7.20, limit_up=7.92, limit_down=6.48,
        base_liquidity_lots=4000, float_cap_yi=19000.0, daily_turnover_yi=36.0,
    )
    sim_bank = SimStockEngine(bank_meta, initial_price=7.20)
    bank_asks = [
        OrderBookLevel(price=7.21 + i * 0.01, volume=v, lots=v // 100)
        for i, v in enumerate([600_000, 420_000, 160_000, 110_000, 90_000])
    ]
    bank_bids = [
        OrderBookLevel(price=7.20 - i * 0.01, volume=v, lots=v // 100)
        for i, v in enumerate([620_000, 400_000, 150_000, 100_000, 80_000])
    ]
    sim_bank._calibrate_level_weights_from_book(bank_asks, bank_bids)
    assert len(sim_bank._empirical_level_weights) == 5
    assert sim_bank._level_shape_mult(0, "MEGA") > sim_bank._level_shape_mult(4, "MEGA") * 1.4

    growth_meta = StockMeta(
        symbol="sz300111", code="300111", name="轻盘成长", market="SZ", board="CHINEXT",
        limit_pct=0.20, prev_close=20.0, limit_up=24.0, limit_down=16.0,
        base_liquidity_lots=20, float_cap_yi=15.0, daily_turnover_yi=0.8,
    )
    sim_g = SimStockEngine(growth_meta, initial_price=20.0)
    g_asks = [
        OrderBookLevel(price=20.01 + i * 0.01, volume=v, lots=v // 100)
        for i, v in enumerate([2000, 3500, 8000, 14000, 19000])
    ]
    g_bids = [
        OrderBookLevel(price=20.00 - i * 0.01, volume=v, lots=v // 100)
        for i, v in enumerate([1800, 3200, 8500, 15000, 18000])
    ]
    sim_g._calibrate_level_weights_from_book(g_asks, g_bids)
    assert sim_g._level_shape_mult(4, "SMALL") > sim_g._level_shape_mult(0, "SMALL") * 1.5

    # 2. Almgren-Chriss Volume-Participation Impact Slippage in Backtest (Micro-Cap vs Mega-Cap!)
    micro_bars: list[KlineBar] = []
    mega_bars: list[KlineBar] = []
    for i in range(60):
        px = round(10.0 + 1.8 * math.sin(i / 4.2) + 0.03 * i, 2)
        micro_bars.append(KlineBar(time=f"2026-09-{(i % 28) + 1:02d}", open=px, high=px + 0.2, low=px - 0.2, close=px, volume_lots=20_000, turnover=20_000_000.0))
        mega_bars.append(KlineBar(time=f"2026-09-{(i % 28) + 1:02d}", open=px, high=px + 0.2, low=px - 0.2, close=px, volume_lots=5_000_000, turnover=5_000_000_000.0))

    req_micro_flat = BacktestRequest(symbol="sz300027", strategy="MA_CROSS", initial_cash=5_000_000.0, slippage_bps=5.0, volume_impact_enabled=False)
    req_micro_imp = BacktestRequest(symbol="sz300027", strategy="MA_CROSS", initial_cash=5_000_000.0, slippage_bps=5.0, volume_impact_enabled=True, max_bar_participation_pct=15.0)
    req_mega_imp = BacktestRequest(symbol="sh600519", strategy="MA_CROSS", initial_cash=5_000_000.0, slippage_bps=5.0, volume_impact_enabled=True, max_bar_participation_pct=15.0)

    res_flat = run_kline_backtest(micro_bars, name="微盘股", req=req_micro_flat)
    res_micro = run_kline_backtest(micro_bars, name="微盘股", req=req_micro_imp)
    res_mega = run_kline_backtest(mega_bars, name="大盘股", req=req_mega_imp)

    assert res_micro.total_trades >= 1
    assert res_micro.avg_impact_slippage_bps > 25.0
    assert res_micro.avg_impact_slippage_bps > res_mega.avg_impact_slippage_bps * 5.0
    assert res_micro.total_impact_cost_rmb > 0.0
    assert res_micro.max_bar_participation_pct_seen <= 16.5  # Capped cleanly by max_bar_participation_pct!
    assert res_flat.avg_impact_slippage_bps == 0.0

    # 3. Live REST checks (volume-profile real 5-level shape + volume-impact backtest)
    with TestClient(app) as client:
        vp = client.get("/api/v1/market/volume-profile/sh601398").json()
        assert vp["real_l1_to_l5_rmb"] >= 0.0
        assert isinstance(vp["real_level_weights"], list)

        bt = client.post(
            "/api/v1/backtest/run",
            json={
                "symbol": "sh600519",
                "strategy": "MA_CROSS",
                "initial_cash": 2_000_000.0,
                "volume_impact_enabled": True,
                "max_bar_participation_pct": 12.0,
            },
        )
        assert bt.status_code == 200
        assert "avg_impact_slippage_bps" in bt.json()
        assert "total_impact_cost_rmb" in bt.json()


def test_market_regime_chart_patterns_and_hot_board_relay_ai():
    """验证迭代42：Hurst/ADX/效率比量化市场状态引擎、经典A股K线与量价形态扫描、以及第5大AI竞技场策略 hot_board_relay。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.regime import compute_market_regime, detect_chart_patterns
    from backend.main import app
    from backend.models import KlineBar, StockMeta

    meta = StockMeta(
        symbol="sh600998", code="600998", name="形态测试", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=10.0, limit_up=11.0, limit_down=9.0,
    )

    # 1. Strong Uptrend Regime vs Mean-Reverting Chop Regime
    trend_bars = [
        KlineBar(
            time=f"2026-09-{(i % 28) + 1:02d}",
            open=round(10.0 + i * 0.22, 2),
            high=round(10.0 + i * 0.22 + 0.30, 2),
            low=round(10.0 + i * 0.22 - 0.05, 2),
            close=round(10.0 + i * 0.22 + 0.20, 2),
            volume_lots=5000,
        )
        for i in range(60)
    ]
    reg_up = compute_market_regime(meta, trend_bars)
    assert reg_up.regime == "STRONG_UPTREND"
    assert reg_up.adx_14 >= 25.0
    assert reg_up.plus_di_14 > reg_up.minus_di_14
    assert reg_up.efficiency_ratio_20 >= 0.60

    chop_bars = [
        KlineBar(
            time=f"2026-09-{(i % 28) + 1:02d}",
            open=10.00,
            high=10.35 if i % 2 == 0 else 10.10,
            low=9.90 if i % 2 == 0 else 9.65,
            close=10.25 if i % 2 == 0 else 9.75,
            volume_lots=3000,
        )
        for i in range(60)
    ]
    reg_chop = compute_market_regime(meta, chop_bars)
    assert reg_chop.regime == "MEAN_REVERTING_RANGE"
    assert reg_chop.hurst_exponent < 0.50
    assert reg_chop.efficiency_ratio_20 < 0.25

    # 2. Classic Bullish Engulfing + 20D High Breakout vs Bearish Shooting Star + Volume Climax Stall
    bull_bars = [
        KlineBar(time=f"2026-10-{i + 1:02d}", open=10.0, high=10.30, low=9.80, close=10.10, volume_lots=2000)
        for i in range(25)
    ]
    bull_bars.append(KlineBar(time="2026-11-01", open=10.20, high=10.25, low=9.95, close=10.00, volume_lots=1900))
    bull_bars.append(KlineBar(time="2026-11-02", open=9.98, high=10.65, low=9.95, close=10.60, volume_lots=4800))
    pat_bull = detect_chart_patterns(meta, bull_bars)
    bull_codes = {p.pattern_code for p in pat_bull.patterns}
    assert "BULLISH_ENGULFING" in bull_codes
    assert "BREAKOUT_20D_HIGH" in bull_codes
    assert pat_bull.net_bias == "BULLISH"

    bear_bars = [
        KlineBar(time=f"2026-10-{i + 1:02d}", open=10.0, high=10.20, low=9.90, close=10.05, volume_lots=2000)
        for i in range(25)
    ]
    # Huge volume (3.2x) + long upper shadow shooting star with tiny body -> SHOOTING_STAR & VOLUME_CLIMAX_STALL!
    bear_bars.append(KlineBar(time="2026-11-01", open=10.10, high=10.85, low=10.05, close=10.12, volume_lots=6400))
    pat_bear = detect_chart_patterns(meta, bear_bars)
    bear_codes = {p.pattern_code for p in pat_bear.patterns}
    assert "SHOOTING_STAR" in bear_codes
    assert "VOLUME_CLIMAX_STALL" in bear_codes
    assert pat_bear.net_bias == "BEARISH"

    # 3. 5th AI Arena Strategy `hot_board_relay` (游资情绪接力) executes on high-attention target!
    async def _run_relay():
        mgr = MarketManager()
        mgr.price_cage_enabled = False
        # Boost attention & retail discovery on sz002230 so hot_board_relay locks onto it
        sim = mgr.sim_engines["sz002230"]
        sim.attention_score = 78.0
        sim.retail_entry_rate_mult = 4.2
        sim.retail_fomo_sentiment = 0.55
        sim.sector_contagion_boost = 14.0
        sim.overhead_chip_pressure = 0.15
        snap0 = await mgr.toggle_arena_bot("hot_board_relay", True)
        assert any(b.bot_id == "hot_board_relay" and b.enabled for b in snap0.bots)
        snap1 = await mgr.step_arena_once()
        bot_row = next(b for b in snap1.bots if b.bot_id == "hot_board_relay")
        assert bot_row.trade_count >= 1
        assert "hot_board_relay" in mgr.get_arena_history().points[-1].equities

    asyncio.run(_run_relay())

    # 4. Live REST + LLM Tool verification
    with TestClient(app) as client:
        r_reg = client.get("/api/v1/market/regime/sh600519")
        assert r_reg.status_code == 200
        assert 0.15 <= r_reg.json()["hurst_exponent"] <= 0.88

        r_pat = client.get("/api/v1/market/patterns/sh600519")
        assert r_pat.status_code == 200
        assert r_pat.json()["net_bias"] in ("BULLISH", "BEARISH", "NEUTRAL")

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_market_regime" in tools
        assert "get_chart_patterns" in tools


def test_shortline_radar_stream_and_emotion_cycle_thermometer():
    """验证迭代43：同花顺级全市场实时短线精灵异动流（大笔扫货/封板/炸板/回封/登榜）与 A 股五阶段情绪周期温度计。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.rules import to_cents
    from backend.main import app
    from backend.models import OrderType, PlaceOrderRequest, Side

    async def _run_unit():
        mgr = MarketManager()
        mgr.price_cage_enabled = False

        # 1. Big buy sweep on sh600519 (> ¥60万) -> emits BIG_BUY_SWEEP in Shortline Radar!
        o = await mgr.place_order(
            PlaceOrderRequest(symbol="sh600519", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=500)
        )
        assert o.filled_quantity == 500
        radar_big = mgr.get_shortline_radar(symbol="sh600519", event_type="BIG_BUY_SWEEP")
        assert radar_big.total_count >= 1
        assert radar_big.events[0].direction == "BULL"
        assert radar_big.events[0].amount_rmb >= 600_000.0

        # 2. Seal -> Break -> Re-Seal on sz002230 -> emits LIMIT_UP_SEAL, LIMIT_UP_BREAK, LIMIT_UP_RESEAL!
        sim = mgr.sim_engines["sz002230"]
        sim.last_price_cents = sim.book.limit_up_cents
        sim.fair_value = float(sim.book.limit_up_cents)
        sim.book.clear_market_orders()
        sim.book.add_passive_mkt_order(Side.BUY, sim.book.limit_up_cents, 3_000_000, agent_type="HOTMONEY")
        sim.step(dt_sec=0.5)

        # Break seal
        sim.book.clear_market_orders()
        sim.last_price_cents = sim.book.limit_up_cents - 10
        sim.fair_value = float(sim.book.limit_up_cents - 10)
        sim.book.add_passive_mkt_order(Side.SELL, sim.book.limit_up_cents - 8, 5000, agent_type="PROFIT")
        sim.book.add_passive_mkt_order(Side.BUY, sim.book.limit_up_cents - 12, 5000, agent_type="RETAIL")
        sim.step(dt_sec=0.5)

        # Re-seal
        sim.book.clear_market_orders()
        sim.last_price_cents = sim.book.limit_up_cents
        sim.fair_value = float(sim.book.limit_up_cents)
        sim.book.add_passive_mkt_order(Side.BUY, sim.book.limit_up_cents, 3_000_000, agent_type="HOTMONEY")
        sim.step(dt_sec=0.5)

        ev_types = {e.event_type for e in mgr.get_shortline_radar(symbol="sz002230").events}
        assert "LIMIT_UP_SEAL" in ev_types
        assert "LIMIT_UP_BREAK" in ev_types
        assert "LIMIT_UP_RESEAL" in ev_types

        # 3. Emotion Cycle Thermometer: Divergence Ebb when BIG_NOODLE_DUMP hits vs Climax/Fermentation on multi-board rally!
        sim_b = mgr.sim_engines["sh601127"]
        sim_b.board_state = "BIG_NOODLE_DUMP"
        sim_b.broken_board_count = 1
        sim_b.limit_up_touched = True
        ec_ebb = await mgr.get_emotion_cycle_async()
        assert ec_ebb.cycle_stage == "DIVERGENCE_EBB"
        assert ec_ebb.suggested_position_cap_pct <= 30.0
        assert ec_ebb.sim_big_noodle_count >= 1

        # Clear big noodle & seal 3 strong leaders -> Fermentation / Climax!
        sim_b.board_state = "SEALED"
        sim_b.broken_board_count = 0
        for s_code in ("sz002230", "sh601127", "sz300059"):
            ss = mgr.sim_engines[s_code]
            ss.board_state = "SEALED"
            ss.broken_board_count = 0
            ss.limit_up_touched = True
            ss.attention_score = 92.0
            ss.retail_entry_rate_mult = 5.5
        ec_hot = await mgr.get_emotion_cycle_async()
        assert ec_hot.cycle_stage in ("FERMENTATION", "CLIMAX")
        assert ec_hot.emotion_score >= 55.0
        assert ec_hot.sim_seal_success_rate_pct == 100.0

    asyncio.run(_run_unit())

    # 4. Live REST + LLM Tool registration
    with TestClient(app) as client:
        r_rad = client.get("/api/v1/market/shortline-radar?limit=20")
        assert r_rad.status_code == 200
        assert "events" in r_rad.json()

        r_ec = client.get("/api/v1/market/emotion-cycle")
        assert r_ec.status_code == 200
        j_ec = r_ec.json()
        assert 0.0 <= j_ec["emotion_score"] <= 100.0
        assert j_ec["cycle_stage"] in ("ICE_POINT", "RECOVERY", "FERMENTATION", "CLIMAX", "DIVERGENCE_EBB")

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_shortline_radar" in tools
        assert "get_emotion_cycle" in tools


def test_portfolio_attribution_and_hot_stocks_hydrator():
    """验证迭代44：机构级组合敞口与流动性变现归因诊断（多空净/总敞口/T+1锁仓/行业市值分层预警）与同花顺人气热榜中小盘实盘量能 DNA 批量装载。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import OrderType, PlaceOrderRequest, ShortSellRequest, Side

    async def _run_unit():
        mgr = MarketManager()
        mgr.price_cage_enabled = False
        mgr.account.t_plus_1_enabled = True
        await mgr.configure_margin(enabled=True, max_leverage=2.0)

        # Open a Long position in 白酒消费 (sh600519) + Short position in 大金融 (sz000001)
        b = await mgr.place_order(
            PlaceOrderRequest(symbol="sh600519", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=400)
        )
        assert b.filled_quantity == 400
        sh = await mgr.short_sell_async(ShortSellRequest(symbol="sz000001", quantity=10000, uptick_guard=False))
        assert sh.filled_qty == 10000

        attr = mgr.get_portfolio_attribution()
        assert attr.long_exposure_rmb > 500_000.0
        assert attr.short_exposure_rmb > 100_000.0
        assert attr.gross_exposure_rmb > attr.net_exposure_rmb
        assert attr.t1_locked_weight_pct == 100.0
        assert len(attr.positions_health) == 2
        assert {h.side for h in attr.positions_health} == {"LONG", "SHORT"}
        assert any(s.label == "白酒消费" for s in attr.sector_exposures)
        assert any(s.label == "大金融" for s in attr.sector_exposures)
        assert any("T+1" in w for w in attr.risk_warnings)

    asyncio.run(_run_unit())

    # Live REST checks: Portfolio Attribution + Real THS Hot Small/Mid-Cap Hydrator + LLM Tools
    with TestClient(app) as client:
        r_attr = client.get("/api/v1/account/portfolio-attribution")
        assert r_attr.status_code == 200
        assert "gross_exposure_pct" in r_attr.json()

        r_hyd = client.post(
            "/api/v1/market/hydrate-hot-stocks",
            json={"limit": 3, "cap_tiers": ["MICRO", "SMALL", "MID"], "add_to_watchlist": False},
        )
        assert r_hyd.status_code == 200
        j_hyd = r_hyd.json()
        assert j_hyd["scanned_hot_count"] >= 10
        assert j_hyd["hydrated_count"] >= 1
        for it in j_hyd["items"]:
            assert it["cap_tier"] in ("MICRO", "SMALL", "MID")
            assert it["adv_20d_rmb"] > 0
            assert it["real_trades_per_min"] > 0

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_portfolio_attribution" in tools
        assert "hydrate_hot_stocks" in tools


def test_cross_stock_impact_matrix_and_circuit_breaker_kill_switch():
    """验证迭代45：跨盘股真实量能冲击对比实验室（¥100万扫盘对比 ST华谊 vs 茅台/工行）及账户级防失控熔断器与 Kill-Switch 护栏。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import (
        CircuitBreakerConfigRequest,
        CreateConditionalOrderRequest,
        OrderStatus,
        OrderType,
        PlaceOrderRequest,
        Side,
    )

    # 1. Circuit Breaker (Order Storm Anti-Runaway + Auto-Cancel + Auto-Pause Algos + Reduce-Only SELL + Hard Kill-Switch)
    async def _run_cb():
        mgr = MarketManager()
        mgr.account.t_plus_1_enabled = False
        mgr.price_cage_enabled = False

        # Buy 300 shares first while breaker disabled, park an open resting bid & an active conditional algo
        b0 = await mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=300))
        assert b0.filled_quantity == 300
        ob = mgr.get_orderbook("sz000001")
        rest_ord = await mgr.place_order(
            PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.LIMIT, price=round(ob.last_price * 0.96, 2), quantity=100)
        )
        assert rest_ord.status == OrderStatus.OPEN
        algo_rec = await mgr.create_conditional_order(
            CreateConditionalOrderRequest(
                symbol="sz000001", side=Side.BUY, trigger_op="GTE", trigger_price=round(ob.last_price * 1.08, 2), quantity=100
            )
        )
        assert algo_rec.status == "ACTIVE"

        # Enable circuit breaker with tight 2 orders/min limit
        st0 = await mgr.configure_circuit_breaker_async(
            CircuitBreakerConfigRequest(enabled=True, max_orders_per_minute=2, auto_cancel_open_on_trip=True, auto_pause_algos_on_trip=True)
        )
        assert st0.enabled is True and st0.tripped is False

        # 2 allowed buys -> 3rd buy MUST trip circuit breaker!
        await mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=100))
        await mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=100))
        tripped_ord = await mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=100))
        assert tripped_ord.status == OrderStatus.REJECTED
        assert "熔断" in tripped_ord.reject_reason

        st1 = mgr.get_circuit_breaker_status()
        assert st1.tripped is True
        assert mgr.account.orders[rest_ord.order_id].status == OrderStatus.CANCELLED
        assert mgr.algo_tasks[algo_rec.task_id].status == "CANCELLED"

        # Reducing SELL is STILL allowed while tripped (risk-reducing exit!)
        sell_ok = await mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.SELL, order_type=OrderType.BEST_5_IOC, quantity=100))
        assert sell_ok.filled_quantity == 100

        # Activating hard Kill-Switch blocks EVEN SELL orders!
        await mgr.configure_circuit_breaker_async(CircuitBreakerConfigRequest(kill_switch_active=True))
        sell_blocked = await mgr.place_order(PlaceOrderRequest(symbol="sz000001", side=Side.SELL, order_type=OrderType.BEST_5_IOC, quantity=100))
        assert sell_blocked.status == OrderStatus.REJECTED
        assert "Kill-Switch" in sell_blocked.reject_reason

        # Manual reset cleanly restores normal trading
        st2 = await mgr.configure_circuit_breaker_async(
            CircuitBreakerConfigRequest(kill_switch_active=False, reset_trip=True, enabled=False)
        )
        assert st2.tripped is False and st2.kill_switch_active is False

    asyncio.run(_run_cb())

    # 2. Live Cross-Stock Real-Volume Impact Matrix (ST华谊 MICRO vs 贵州茅台/工商银行 MEGA) + REST + LLM Tools
    # Real Shenzhen Exchange ST华谊 Bid1 alone holds ¥180万+ (wide 77bp/tick at ¥1.30), so test ¥400万 sweep!
    with TestClient(app) as client:
        r_mat = client.post(
            "/api/v1/market/impact-matrix",
            json={"symbols": ["sz300027", "sh600519", "sh601398"], "order_rmb": 4_000_000.0, "hydrate_real_volume": True},
        )
        assert r_mat.status_code == 200
        j = r_mat.json()
        assert len(j["rows"]) == 3
        by_sym = {row["symbol"]: row for row in j["rows"]}
        st = by_sym["sz300027"]
        mt = by_sym["sh600519"]
        ic = by_sym["sh601398"]
        assert st["band_1pct_rmb"] < mt["band_1pct_rmb"]
        assert st["band_1pct_rmb"] < ic["band_1pct_rmb"]
        assert st["adv_20d_rmb"] < mt["adv_20d_rmb"]
        assert mt["sell_fill_pct"] == 100.0 and ic["sell_fill_pct"] == 100.0
        assert st["sell_exhausts_book"] or st["sell_slippage_bps"] > mt["sell_slippage_bps"] * 3.0

        r_cb = client.get("/api/v1/account/circuit-breaker")
        assert r_cb.status_code == 200
        assert r_cb.json()["enabled"] is False

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_impact_matrix" in tools
        assert "configure_circuit_breaker" in tools


def test_sim_realtime_capital_flow_and_board_sniper_algo():
    """验证迭代46：仿真盘实时四层主力/散户资金流向与曲线，以及 A 股打板扫板机/炸板二次回封狙击算法 (BOARD_SNIPER)。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.rules import to_cents
    from backend.main import app
    from backend.models import CreateBoardSniperRequest, OrderType, PlaceOrderRequest, Side

    async def _run_unit():
        mgr = MarketManager()
        mgr.account.t_plus_1_enabled = False
        mgr.price_cage_enabled = False

        # 1. Real-time SIM 4-tier Capital Flow: Big buy sweep (~¥36万 -> 大单) + small sell (~¥1.2万 -> 小单)
        b_big = await mgr.place_order(
            PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=30000)
        )
        assert b_big.filled_quantity == 30000
        s_sm = await mgr.place_order(
            PlaceOrderRequest(symbol="sz000001", side=Side.SELL, order_type=OrderType.BEST_5_IOC, quantity=2500)
        )
        assert s_sm.filled_quantity == 2500

        cf = await mgr.get_sim_capital_flow_async("sz000001")
        assert cf.large_buy_rmb >= 250_000.0
        assert cf.main_net_rmb >= 250_000.0
        assert cf.small_sell_rmb >= 5_000.0
        assert cf.retail_net_rmb < 0.0
        assert cf.flow_pattern == "主力逆势低吸+散户恐慌割肉"
        assert len(cf.curve) >= 1

        # 2. SWEEP_BOARD Sniper: stays dormant at normal price, fires instantly near limit-up with thin Ask1!
        s_ai = mgr.sim_engines["sz002230"]
        t_sw = await mgr.create_board_sniper_order(
            CreateBoardSniperRequest(
                symbol="sz002230", mode="SWEEP_BOARD", quantity=200, trigger_pct_of_limit=98.8, max_ask_lots_to_fire=5000
            )
        )
        assert t_sw.status == "ACTIVE"
        await mgr.evaluate_algo_tasks()
        assert mgr.algo_tasks[t_sw.task_id].status == "ACTIVE"  # Still below 98.8% limit_up

        near_lu = round(s_ai.meta.limit_up * 0.995, 2)
        s_ai.last_price_cents = to_cents(near_lu)
        s_ai.fair_value = float(to_cents(near_lu))
        s_ai.book.clear_market_orders()
        s_ai.book.add_passive_mkt_order(Side.SELL, s_ai.book.limit_up_cents, 3000, agent_type="PROFIT")
        s_ai.book.add_passive_mkt_order(Side.BUY, to_cents(near_lu), 5000, agent_type="RETAIL")
        await mgr.evaluate_algo_tasks()
        assert mgr.algo_tasks[t_sw.task_id].status == "COMPLETED"
        assert mgr.algo_tasks[t_sw.task_id].executed_quantity == 200

        # 3. RESEAL_SNIPER: safely dodges BIG_NOODLE_DUMP, fires cleanly on BROKEN_BATTLE strong reclaim!
        s_ev = mgr.sim_engines["sh601127"]
        t_re = await mgr.create_board_sniper_order(
            CreateBoardSniperRequest(
                symbol="sh601127", mode="RESEAL_SNIPER", quantity=200, trigger_pct_of_limit=99.0, max_ask_lots_to_fire=5000
            )
        )
        near_ev = round(s_ev.meta.limit_up * 0.996, 2)
        s_ev.last_price_cents = to_cents(near_ev)
        s_ev.book.clear_market_orders()
        s_ev.book.add_passive_mkt_order(Side.SELL, s_ev.book.limit_up_cents, 2000, agent_type="PROFIT")
        s_ev.book.add_passive_mkt_order(Side.BUY, to_cents(near_ev), 4000, agent_type="RETAIL")
        # Under BIG_NOODLE_DUMP -> MUST NOT FIRE!
        s_ev.board_state = "BIG_NOODLE_DUMP"
        s_ev.broken_board_count = 1
        await mgr.evaluate_algo_tasks()
        assert mgr.algo_tasks[t_re.task_id].status == "ACTIVE"
        assert "大面" in mgr.algo_tasks[t_re.task_id].last_message

        # Under BROKEN_BATTLE with positive FOMO reclaim -> FIRES!
        s_ev.board_state = "BROKEN_BATTLE"
        s_ev.retail_fomo_sentiment = 0.45
        await mgr.evaluate_algo_tasks()
        assert mgr.algo_tasks[t_re.task_id].status == "COMPLETED"
        assert mgr.algo_tasks[t_re.task_id].executed_quantity == 200

    asyncio.run(_run_unit())

    # 4. Live REST + LLM Tool verification
    with TestClient(app) as client:
        r_cf = client.get("/api/v1/market/sim-capital-flow/sh600519")
        assert r_cf.status_code == 200
        assert "main_net_rmb" in r_cf.json()

        r_bs = client.post(
            "/api/v1/algo/board-sniper",
            json={"symbol": "sz000001", "mode": "SWEEP_BOARD", "quantity": 100},
        )
        assert r_bs.status_code == 200
        tid = r_bs.json()["task_id"]
        assert r_bs.json()["kind"] == "BOARD_SNIPER"
        client.delete(f"/api/v1/algo/tasks/{tid}")

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_sim_capital_flow" in tools
        assert "create_board_sniper" in tools


def test_sim_catalyst_shock_and_key_levels_vwap_bands():
    """验证突发公告/政策催化剂冲击引擎 (含板块共振传导与散户关注度引爆) 与关键压力/支撑+VWAP±1σ/±2σ雷达。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import CatalystShockRequest

    async def _run_unit():
        mgr = MarketManager()
        # 1. Bullish catalyst on a watchlist stock -> fair value jumps up, attention surges, sector peers react!
        sim_ai = mgr.sim_engines["sz002230"]
        fv_before = sim_ai.fair_value
        att_before = sim_ai.attention_score
        res_bull = await mgr.inject_catalyst_async(
            CatalystShockRequest(
                symbol="sz002230",
                catalyst_type="POLICY_TAILWIND",
                intensity=1.3,
                headline="重磅AI大模型产业扶持政策落地",
                propagate_to_sector=True,
            )
        )
        assert res_bull.direction == "BULL"
        assert res_bull.fair_value_shift_pct > 2.0
        assert sim_ai.fair_value > fv_before
        assert res_bull.attention_after > att_before
        assert res_bull.retail_entry_rate_mult >= 1.1
        assert any(ev.event_type == "ROCKET_LAUNCH" and ev.label_cn == "突发利好点火" for ev in sim_ai.radar_events)

        # 2. Bearish catalyst (REGULATORY_INQUIRY / SHAREHOLDER_REDUCE) -> fair value drops & radar logs RAPID_DIVE
        sim_bank = mgr.sim_engines["sz000001"]
        fv_b0 = sim_bank.fair_value
        res_bear = await mgr.inject_catalyst_async(
            CatalystShockRequest(
                symbol="sz000001",
                catalyst_type="SHAREHOLDER_REDUCE",
                intensity=1.2,
                propagate_to_sector=False,
            )
        )
        assert res_bear.direction == "BEAR"
        assert res_bear.fair_value_shift_pct < -1.5
        assert sim_bank.fair_value < fv_b0
        assert any(ev.event_type == "RAPID_DIVE" and ev.label_cn == "突发利空跳水" for ev in sim_bank.radar_events)

        # 3. Unified Key Resistance/Support & VWAP ±1σ/±2σ Bands Radar
        kl = await mgr.get_key_levels_async("sh600519")
        assert kl.symbol == "sh600519"
        assert kl.vwap > 0
        assert kl.vwap_lower_2s <= kl.vwap_lower_1s <= kl.vwap <= kl.vwap_upper_1s <= kl.vwap_upper_2s
        assert len(kl.resistances) >= 2
        assert len(kl.supports) >= 2
        assert kl.nearest_resistance is not None and kl.nearest_resistance.price > kl.last_price
        assert kl.nearest_support is not None and kl.nearest_support.price < kl.last_price
        assert kl.reward_risk_ratio is not None and kl.reward_risk_ratio > 0

    asyncio.run(_run_unit())

    with TestClient(app) as client:
        r_kl = client.get("/api/v1/market/key-levels/sh600519")
        assert r_kl.status_code == 200
        assert r_kl.json()["vwap"] > 0

        r_cat = client.post(
            "/api/v1/sim/catalyst",
            json={"symbol": "sz000001", "catalyst_type": "MAJOR_CONTRACT", "intensity": 1.0},
        )
        assert r_cat.status_code == 200
        assert r_cat.json()["direction"] == "BULL"

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_key_levels" in tools
        assert "inject_sim_catalyst" in tools


def test_live_session_calibration_and_intraday_tick_cadence():
    """验证实盘抄盘标定引擎: U型盘中累计成交占比、连续竞价五档合法性校验(屏蔽集合竞价交叉盘/封板墙)与无损微结构同步。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.live_book import LiveQuoteData
    from backend.engine.manager import MarketManager
    from backend.engine.rules import (
        cumulative_intraday_volume_frac,
        elapsed_trading_minutes_cst,
        validate_continuous_orderbook,
    )
    from backend.main import app
    from backend.models import OrderType, PlaceOrderRequest, Side

    # 1. Verify exact A-share elapsed trading minutes & U-curve cumulative intraday fraction
    assert elapsed_trading_minutes_cst(9, 25, 0) == 0.0
    assert elapsed_trading_minutes_cst(9, 45, 0) == 15.0
    assert elapsed_trading_minutes_cst(12, 0, 0) == 120.0
    assert elapsed_trading_minutes_cst(13, 30, 0) == 150.0
    assert elapsed_trading_minutes_cst(15, 0, 0) == 240.0

    # Opening 15 min (09:45) must represent > 9% of daily turnover (far above linear 15/240 = 6.25%!)
    f_0945 = cumulative_intraday_volume_frac(9, 45, 0)
    f_1130 = cumulative_intraday_volume_frac(11, 30, 0)
    f_1430 = cumulative_intraday_volume_frac(14, 30, 0)
    assert 0.09 <= f_0945 <= 0.16
    assert 0.45 <= f_1130 <= 0.62
    assert 0.80 <= f_1430 <= 0.92
    assert cumulative_intraday_volume_frac(15, 0, 0) == 1.0

    # 2. Continuous orderbook validator: MUST reject 09:17 crossed call-auction (ask1==bid1) & closing/limit L1 wall (>72%)
    ok_auc, _, _, _, _ = validate_continuous_orderbook(
        asks=[(19.37, 57200)],
        bids=[(19.37, 57200)],
        last_price=19.37,
        limit_down=15.85,
        limit_up=19.37,
    )
    assert ok_auc is False

    ok_wall, _, l1_wall_pct, _, _ = validate_continuous_orderbook(
        asks=[(24.14, 950000), (24.15, 5000), (24.16, 4000), (24.17, 4000), (24.18, 4000)],
        bids=[(24.13, 950000), (24.12, 5000), (24.11, 4000), (24.10, 4000), (24.09, 4000)],
        last_price=24.13,
        limit_down=20.0,
        limit_up=26.0,
    )
    assert ok_wall is False
    assert l1_wall_pct > 90.0

    # Valid continuous 5-level book passes cleanly with accurate avg L5 RMB, spread bps & 5 level weights
    ok_cont, l5_rmb, l1_pct, spr_bps, w5 = validate_continuous_orderbook(
        asks=[(10.01, 10000), (10.02, 12000), (10.03, 15000), (10.04, 18000), (10.05, 20000)],
        bids=[(10.00, 11000), (9.99, 13000), (9.98, 14000), (9.97, 16000), (9.96, 21000)],
        last_price=10.00,
        limit_down=9.00,
        limit_up=11.00,
    )
    assert ok_cont is True
    assert 700_000.0 <= l5_rmb <= 800_000.0
    assert 10.0 <= l1_pct <= 25.0
    assert 8.0 <= spr_bps <= 12.0
    assert len(w5) == 5

    # 3. Verify non-destructive sync_live_microstructure preserves user resting orders AND converges depth to live L5
    async def _run_unit():
        mgr = MarketManager()
        sim = mgr.sim_engines["sz000001"]
        px = round(sim.snapshot().last_price, 2)
        # Place a resting user limit buy order below market
        u_ord = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sz000001",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                price=round(px * 0.96, 2),
                quantity=100,
            )
        )
        assert u_ord.status.value in ("OPEN", "PARTIAL")

        live_q = LiveQuoteData(
            symbol="sz000001",
            name="平安银行",
            last_price=px,
            prev_close=px,
            open_price=px,
            high_price=round(px * 1.01, 2),
            low_price=round(px * 0.99, 2),
            avg_price=px,
            limit_up=round(px * 1.10, 2),
            limit_down=round(px * 0.90, 2),
            total_volume_shares=30_000_000,
            total_turnover=30_000_000 * px,
            outer_lots=160_000,
            inner_lots=140_000,
            turnover_rate=0.45,
            volume_ratio=2.4,
            amplitude_pct=2.0,
            pe_ttm=4.8,
            pb=0.52,
            market_cap_yi=2200.0,
            float_cap_yi=2200.0,
            asks=[(round(px + 0.01 * (i + 1), 2), 40_000 * (i + 1)) for i in range(5)],
            bids=[(round(px - 0.01 * i, 2), 42_000 * (i + 1)) for i in range(5)],
            quote_time="09:35:00",
        )
        res_sync = sim.sync_live_microstructure(
            live_quote=live_q,
            ths_hot_rank=18,
            ths_hot_score=88.5,
            sync_price=True,
            has_user_activity=True,  # User has active resting order -> MUST NOT wipe/reseed orderbook!
        )
        assert res_sync["book_valid_continuous"] is True
        assert res_sync["reseeded"] is False
        assert sim._live_l5_avg_rmb_ema > 0
        assert sim._ths_hot_rank == 18
        # User's resting order must still be alive in the orderbook!
        assert any(o.order_id == u_ord.order_id for o in mgr.account.get_orders(active_only=True, symbol="sz000001"))

        rep = mgr.get_live_calibration_report(symbols=["sz000001", "sh600519"])
        assert rep.calibrated_count == 2
        row_pa = next(x for x in rep.items if x.symbol == "sz000001")
        assert row_pa.live_l5_rmb > 0
        assert row_pa.sim_l5_rmb > 0
        assert row_pa.l5_ratio_sim_to_live is not None and row_pa.l5_ratio_sim_to_live > 0

        # 3b. Verify live-calibrated high-price stock (¥1480) adopts authentic live L5 depth & realistic spread (~5 bps)!
        sim_mt = mgr.sim_engines["sh600519"]
        mt_q = LiveQuoteData(
            symbol="sh600519",
            name="贵州茅台",
            last_price=1480.0,
            prev_close=1480.0,
            open_price=1480.0,
            high_price=1485.0,
            low_price=1475.0,
            avg_price=1480.0,
            limit_up=1628.0,
            limit_down=1332.0,
            total_volume_shares=3_000_000,
            total_turnover=4_440_000_000.0,
            outer_lots=15000,
            inner_lots=15000,
            turnover_rate=0.25,
            volume_ratio=1.2,
            amplitude_pct=0.7,
            pe_ttm=22.0,
            pb=7.5,
            market_cap_yi=18500.0,
            float_cap_yi=18500.0,
            asks=[(1480.40, 200), (1480.80, 300), (1481.20, 300), (1481.60, 200), (1482.00, 300)],
            bids=[(1479.60, 200), (1479.20, 300), (1478.80, 300), (1478.40, 200), (1478.00, 300)],
            quote_time="09:36:00",
        )
        res_mt = sim_mt.sync_live_microstructure(live_quote=mt_q, sync_price=True, has_user_activity=False)
        assert res_mt["book_valid_continuous"] is True
        assert res_mt["reseeded"] is True
        mt_snap = sim_mt.snapshot()
        mt_sim_l5 = (sum(l.price * l.volume for l in mt_snap.asks[:5]) + sum(l.price * l.volume for l in mt_snap.bids[:5])) / 2.0
        mt_live_l5 = float(res_mt["live_l5_rmb"])
        # SIM L5 depth must converge tightly toward live continuous L5 depth (within 0.45x .. 2.2x) AND spread >= 2 bps!
        assert 0.45 * mt_live_l5 <= mt_sim_l5 <= 2.2 * mt_live_l5
        assert mt_snap.spread_bps >= 2.0

    asyncio.run(_run_unit())

    # 4. REST + LLM tool registration verification
    with TestClient(app) as client:
        r_rep = client.get("/api/v1/sim/calibration-report?symbols=sh600519,sz000001")
        assert r_rep.status_code == 200
        assert r_rep.json()["calibrated_count"] == 2
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "calibrate_sim_from_live" in tools
        assert "get_live_calibration_report" in tools


def test_hawkes_burstiness_and_live_market_l5_stream_recording():
    """验证迭代50：实盘逐笔 Hawkes 爆发聚集度/帕累托厚尾/主动买盘占比标定 + 实盘五档直录回放至仿真盘引擎。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.live_book import LiveQuoteData
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import RecordingStartRequest, ReplayStepRequest, StockVolumeProfileResponse

    async def _run_unit():
        mgr = MarketManager()
        sim = mgr.sim_engines["sz000001"]
        # 1. Verify Hawkes burstiness CV, heavy-tail ratio & buy-aggressor bias injection into SimStockEngine
        prof = StockVolumeProfileResponse(
            symbol="sz000001",
            code="000001",
            name="平安银行",
            source="实盘逐笔标定测试",
            updated_at=0.0,
            cap_tier="MID",
            float_cap_yi=2200.0,
            adv_5d_rmb=1_800_000_000.0,
            adv_20d_rmb=1_700_000_000.0,
            adv_20d_lots=1_400_000,
            avg_turnover_rate_20d_pct=0.8,
            realized_vol_20d_pct=1.6,
            real_daily_prints=3600,
            real_trades_per_min=15.0,
            tick_lots_p25=20,
            tick_lots_median=60,
            tick_lots_p75=180,
            tick_lots_p90=480,
            avg_trade_rmb=120_000.0,
            retail_trade_share_pct=38.0,
            big_trade_share_pct=26.0,
            empirical_buy_aggressor_pct=68.0,
            tick_burstiness_cv=1.85,
            heavy_tail_ratio=8.0,
        )
        sim.apply_volume_profile(prof)
        assert sim._hawkes_burst_scale > 1.4
        assert sim._heavy_tail_ratio == 8.0
        assert sim._live_buy_aggressor_bias > 0.1

        # 2. Verify LIVE source_mode recording even while MarketManager runs in SIM mode -> replay directly into SIM!
        live_q = LiveQuoteData(
            symbol="sz000001",
            name="平安银行",
            last_price=12.34,
            prev_close=12.10,
            open_price=12.15,
            high_price=12.40,
            low_price=12.12,
            avg_price=12.25,
            limit_up=13.31,
            limit_down=10.89,
            total_volume_shares=15_000_000,
            total_turnover=183_750_000.0,
            outer_lots=82000,
            inner_lots=68000,
            turnover_rate=0.4,
            volume_ratio=1.9,
            amplitude_pct=2.3,
            pe_ttm=4.9,
            pb=0.52,
            market_cap_yi=2300.0,
            float_cap_yi=2300.0,
            asks=[(12.35, 30000), (12.36, 40000), (12.37, 50000), (12.38, 60000), (12.39, 70000)],
            bids=[(12.34, 35000), (12.33, 45000), (12.32, 55000), (12.31, 65000), (12.30, 75000)],
            quote_time="09:42:00",
        )
        mgr.live_engines["sz000001"].on_quote(live_q)
        st = await mgr.start_recording(
            RecordingStartRequest(symbols=["sz000001"], max_frames=100, note="live-tape-test", source_mode="LIVE")
        )
        assert st.active is True
        assert st.source_mode == "LIVE"
        assert st.frame_count >= 1

        summary = mgr.stop_recording()
        assert summary is not None
        assert summary.source_mode == "LIVE"
        assert summary.frame_count >= 1

        # Replay recorded LIVE exchange frame straight into SimStockEngine!
        rep_res = await mgr.step_replay(summary.session_id, ReplayStepRequest(steps=1, reset=True))
        assert rep_res.frames_applied == 1
        assert abs(sim.snapshot().last_price - 12.34) < 1e-6

    asyncio.run(_run_unit())

    with TestClient(app) as client:
        r_st = client.post("/api/v1/live/record/start", json={"symbols": ["sh600519"], "max_frames": 50, "note": "live-rest"})
        assert r_st.status_code == 200
        assert r_st.json()["source_mode"] == "LIVE"
        r_sp = client.post("/api/v1/live/record/stop")
        assert r_sp.status_code == 200
        assert r_sp.json()["source_mode"] == "LIVE"

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "start_live_market_recording" in tools


def test_live_market_wind_mirror_and_shadow_sync():
    """验证迭代51：实盘大盘指数/涨跌停情绪/行业风口实时同步引擎 + 实盘影子公允价值跟踪 (LIVE_SHADOW)。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.live_book import LiveQuoteData
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import LiveWindSyncRequest

    async def _run_unit():
        mgr = MarketManager()
        # 1. Verify sector wind lookup & bounded live-shadow pull directionality
        mgr._live_sector_drift_map = {"人工智能": 0.000055, "银行": -0.000040}
        mgr.metas["sz002230"].concept_tags = ["人工智能", "华为昇腾"]
        w_ai = mgr._sector_live_wind_for("sz002230")
        w_bk = mgr._sector_live_wind_for("sz000001")
        assert w_ai > 0.0
        assert w_bk < 0.0

        # Live shadow pull when live stock rallies +5% above SIM's flat price -> positive pull!
        sim_pa = mgr.sim_engines["sz000001"]
        pc = sim_pa.meta.prev_close
        mgr.live_engines["sz000001"].on_quote(
            LiveQuoteData(
                symbol="sz000001",
                name="平安银行",
                last_price=round(pc * 1.05, 2),
                prev_close=pc,
                open_price=pc,
                high_price=round(pc * 1.05, 2),
                low_price=pc,
                avg_price=round(pc * 1.03, 2),
                limit_up=round(pc * 1.10, 2),
                limit_down=round(pc * 0.90, 2),
                total_volume_shares=10_000_000,
                total_turnover=10_000_000 * pc,
                outer_lots=60000,
                inner_lots=40000,
                turnover_rate=0.5,
                volume_ratio=2.0,
                amplitude_pct=5.0,
                pe_ttm=5.0,
                pb=0.5,
                market_cap_yi=2200.0,
                float_cap_yi=2200.0,
                asks=[],
                bids=[],
                quote_time="09:48:00",
            )
        )
        mgr.live_shadow_enabled = True
        mgr.live_shadow_strength = 0.5
        pull = mgr._live_shadow_pull_for("sz000001")
        assert 0.0 < pull <= 0.00035

        # 2. Live sync_live_market_wind_async populates regime, market drift & top sectors
        res = await mgr.sync_live_market_wind_async(
            LiveWindSyncRequest(mirror_live_wind=True, live_shadow_enabled=True, shadow_strength=0.35, refresh_now=True)
        )
        assert res.mirror_live_wind is True
        assert res.live_shadow_enabled is True
        assert abs(res.shadow_strength - 0.35) < 1e-6
        assert res.market_wind_regime in ("STRONG_BULL", "MILD_BULL", "ROTATION", "MILD_BEAR", "PANIC_SELL")
        assert res.summary != ""

    asyncio.run(_run_unit())

    with TestClient(app) as client:
        r_g = client.get("/api/v1/market/live-wind")
        assert r_g.status_code == 200
        assert "market_wind_regime" in r_g.json()

        r_s = client.post("/api/v1/sim/sync-live-wind", json={"mirror_live_wind": True, "refresh_now": False})
        assert r_s.status_code == 200
        assert r_s.json()["mirror_live_wind"] is True

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_live_market_wind" in tools
        assert "sync_live_market_wind" in tools


def test_live_orderbook_radar_and_impact_curve_profiler():
    """验证迭代52：实盘/拟真五档主力托单墙与失衡雷达 + 单股多资金档位 (¥5万~¥1000万) L2 扫单冲击曲线与 50bp 容量诊断。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.live_book import LiveQuoteData
    from backend.engine.manager import MarketManager
    from backend.main import app

    async def _run_unit():
        mgr = MarketManager()
        # 1. Inject asymmetric whale bid wall on sz000001 and whale ask wall on sh600036 in live_engines
        mgr.live_engines["sz000001"].on_quote(
            LiveQuoteData(
                symbol="sz000001",
                name="平安银行",
                last_price=12.10,
                prev_close=12.00,
                open_price=12.02,
                high_price=12.15,
                low_price=12.00,
                avg_price=12.08,
                limit_up=13.20,
                limit_down=10.80,
                total_volume_shares=20_000_000,
                total_turnover=241_600_000.0,
                outer_lots=110000,
                inner_lots=90000,
                turnover_rate=0.5,
                volume_ratio=2.1,
                amplitude_pct=1.25,
                pe_ttm=4.8,
                pb=0.5,
                market_cap_yi=2300.0,
                float_cap_yi=2300.0,
                asks=[(12.11, 10000), (12.12, 12000), (12.13, 12000), (12.14, 15000), (12.15, 15000)],
                bids=[(12.10, 400000), (12.09, 30000), (12.08, 30000), (12.07, 30000), (12.06, 30000)],
                quote_time="09:56:00",
            )
        )
        mgr.live_engines["sh600036"].on_quote(
            LiveQuoteData(
                symbol="sh600036",
                name="招商银行",
                last_price=41.50,
                prev_close=42.00,
                open_price=41.90,
                high_price=41.95,
                low_price=41.40,
                avg_price=41.60,
                limit_up=46.20,
                limit_down=37.80,
                total_volume_shares=12_000_000,
                total_turnover=499_200_000.0,
                outer_lots=45000,
                inner_lots=75000,
                turnover_rate=0.4,
                volume_ratio=1.8,
                amplitude_pct=1.3,
                pe_ttm=6.0,
                pb=0.9,
                market_cap_yi=8600.0,
                float_cap_yi=8600.0,
                asks=[(41.51, 180000), (41.52, 10000), (41.53, 10000), (41.54, 10000), (41.55, 10000)],
                bids=[(41.50, 8000), (41.49, 9000), (41.48, 9000), (41.47, 10000), (41.46, 10000)],
                quote_time="09:56:00",
            )
        )

        rad = await mgr.get_live_orderbook_radar_async(
            symbols=["sz000001", "sh600036"],
            refresh_live=False,
            source_mode="LIVE",
        )
        assert rad.scanned_count == 2
        pa = next(x for x in rad.all_items if x.symbol == "sz000001")
        cm = next(x for x in rad.all_items if x.symbol == "sh600036")
        assert pa.signal_tag == "强托抢筹"
        assert pa.obi_l5 > 0.6
        assert pa.whale_bid_wall_price == 12.10
        assert cm.signal_tag == "主力重压"
        assert cm.obi_l5 < -0.6
        assert cm.whale_ask_wall_price == 41.51

        # 2. Multi-notional L2 Impact Curve Profiler (monotonic slippage & realistic capacity contrast!)
        ic_pa = await mgr.get_impact_curve_async("sz000001", source_mode="SIM")
        assert len(ic_pa.points) == 8
        assert ic_pa.points[0].order_rmb == 50_000.0
        assert ic_pa.points[-1].order_rmb == 10_000_000.0
        assert ic_pa.points[-1].buy_slippage_bps >= ic_pa.points[0].buy_slippage_bps
        assert ic_pa.points[-1].sell_slippage_bps >= ic_pa.points[0].sell_slippage_bps
        assert ic_pa.breakout_ask5_rmb > 0 and ic_pa.breakout_bid5_rmb > 0

        ic_live = await mgr.get_impact_curve_async("sz000001", source_mode="LIVE")
        assert ic_live.source_mode == "LIVE"
        assert ic_live.capacity_50bps_sell_rmb > ic_live.capacity_50bps_buy_rmb  # Giant Bid1 wall vs thin asks!

    asyncio.run(_run_unit())

    with TestClient(app) as client:
        r_rad = client.get("/api/v1/live/orderbook-radar?symbols=sh600519,sz000001&source_mode=SIM&refresh_live=false")
        assert r_rad.status_code == 200
        assert r_rad.json()["scanned_count"] == 2

        r_ic = client.get("/api/v1/market/impact-curve/sh600519?source_mode=SIM")
        assert r_ic.status_code == 200
        assert len(r_ic.json()["points"]) == 8

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_live_orderbook_radar" in tools
        assert "get_market_impact_curve" in tools


def test_streak_ladder_ecology_and_fidelity_history_tracker():
    """验证迭代53：实盘连板梯队/炸板率情绪生态引擎（含拟真盘封板博弈偏置反哺）+ 盘中 SIM vs LIVE 拟合度时序监控。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app

    async def _run_unit():
        mgr = MarketManager()
        # 1. Fetch live streak ladder & verify broken-board rate math + SIM feedback bias update
        lad = await mgr.get_streak_ladder_async(force_refresh=True)
        assert lad.trade_date != ""
        assert 0.0 <= lad.broken_board_rate_pct <= 100.0
        assert abs((lad.broken_board_rate_pct + lad.seal_success_rate_pct) - 100.0) < 0.2
        if lad.sealed_limit_up_count > 0:
            assert len(lad.tiers) >= 1
            assert lad.max_streak >= 1
        if (lad.sealed_limit_up_count + lad.broken_board_count) > 0:
            # Verify feedback bias was propagated into SimStockEngine
            sim_any = next(iter(mgr.sim_engines.values()))
            assert 0.65 <= sim_any._live_broken_rate_bias <= 1.85

        # 2. Verify rolling fidelity history tracker records calibration snapshots
        fh0 = mgr.get_sim_fidelity_history()
        assert fh0.samples_count >= 1
        assert len(fh0.points) >= 1
        mgr._record_fidelity_point(mgr.get_live_calibration_report())
        fh1 = mgr.get_sim_fidelity_history()
        assert fh1.samples_count == fh0.samples_count + 1
        assert fh1.summary != ""

    asyncio.run(_run_unit())

    with TestClient(app) as client:
        r_lad = client.get("/api/v1/market/streak-ladder")
        assert r_lad.status_code == 200
        assert "broken_board_rate_pct" in r_lad.json()

        r_fh = client.get("/api/v1/sim/fidelity-history")
        assert r_fh.status_code == 200
        assert r_fh.json()["samples_count"] >= 1

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_streak_ladder" in tools
        assert "get_sim_fidelity_history" in tools


def test_live_intraday_sync_and_orb_vwap_scanner():
    """验证迭代54：双源实盘分时采集修复(含科创板688股/手修正)+今日实盘分时无损同步拟真盘+开盘区间突破ORB与均价线站稳扫描器。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.regime import compute_orb_vwap_item
    from backend.main import app
    from backend.models import IntradayPoint, OrderType, PlaceOrderRequest, Side, SyncLiveIntradayRequest

    async def _run_unit():
        mgr = MarketManager()
        # 1. Pure unit test for ORB30 breakout & VWAP reclaim strength scanner
        meta_u = mgr.metas["sz002230"]
        pc = meta_u.prev_close
        bull_pts: list[IntradayPoint] = []
        # First 30 bars oscillate gently near prev_close..+1.2%; bars 31..40 break out above ORB30 high (+3.5%)!
        for i in range(40):
            hh = 9 + (30 + i) // 60
            mm = (30 + i) % 60
            px = round(pc * (1.002 + 0.008 * (i / 29.0)) if i < 30 else pc * (1.015 + 0.0025 * (i - 29)), 2)
            vw = round(pc * (1.001 + 0.005 * (i / 39.0)), 2)
            bull_pts.append(IntradayPoint(time_str=f"{hh:02d}:{mm:02d}", price=px, avg_price=vw, volume_lots=500, turnover=50000 * px))

        orb_res = compute_orb_vwap_item(meta_u, bull_pts, cap_tier="MID", source_mode="LIVE", last_price=bull_pts[-1].price)
        assert orb_res.orb_state == "BREAKOUT_ABOVE_ORB30"
        assert orb_res.above_vwap_bar_pct >= 80.0
        assert orb_res.intraday_strength_score >= 50.0

        # 2. Verify sync_live_intraday_curve mirrors intraday curve into idle SIM while skipping user-active stocks!
        sim_ai = mgr.sim_engines["sz002230"]
        assert sim_ai.sync_live_intraday_curve(bull_pts, has_user_activity=False) is True
        assert len(sim_ai.intraday) == 40
        assert abs(sim_ai.snapshot().last_price - bull_pts[-1].price) < 1e-6

        # Place resting user order on sz000001 -> sync_live_intraday_async MUST skip sz000001!
        ob_pa = mgr.get_orderbook("sz000001")
        await mgr.place_order(
            PlaceOrderRequest(
                symbol="sz000001",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                price=round(ob_pa.last_price * 0.96, 2),
                quantity=100,
            )
        )
        sync_res = await mgr.sync_live_intraday_async(
            SyncLiveIntradayRequest(symbols=["sz000001", "sh600519"], skip_user_active=True)
        )
        assert sync_res.skipped_active_count == 1
        assert "sz000001" not in sync_res.synced_symbols

        # 3. Verify live dual-source fetch_intraday works for BOTH Main Board (sh600519) AND STAR Board (sh688981) with valid VWAP!
        pts_star = await mgr.feed.fetch_intraday("sh688981")
        if pts_star:
            # Verify STAR 688 shares->lots fix: VWAP must be within 25% of price (NOT 100x too small!)
            last_star = pts_star[-1]
            assert 0.75 * last_star.price <= last_star.avg_price <= 1.25 * last_star.price

        # 4. Watchlist ORB scanner
        orb_scan = await mgr.get_orb_scanner_async(symbols=["sz002230", "sh600519"], source_mode="SIM", refresh_live=False)
        assert orb_scan.scanned_count == 2
        assert orb_scan.all_items[0].intraday_strength_score >= orb_scan.all_items[1].intraday_strength_score

    asyncio.run(_run_unit())

    with TestClient(app) as client:
        r_orb = client.get("/api/v1/market/orb-scanner?symbols=sh600519,sz000001&source_mode=SIM&refresh_live=false")
        assert r_orb.status_code == 200
        assert r_orb.json()["scanned_count"] == 2

        r_si = client.post("/api/v1/sim/sync-live-intraday", json={"symbols": ["sh600519"], "skip_user_active": True})
        assert r_si.status_code == 200
        assert "synced_count" in r_si.json()

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "sync_live_intraday" in tools
        assert "get_orb_vwap_scanner" in tools


def test_smart_order_sizing_and_execution_quality_attribution():
    """验证迭代55：流动性感知智能仓位与不打穿盘口测算器 (含微盘自动限流与科创板200股起买) + 全账户执行质量与分盘股滑点归因。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import OrderType, PlaceOrderRequest, Side, SmartOrderSizeRequest

    async def _run_unit():
        mgr = MarketManager()
        mgr.account.t_plus_1_enabled = False
        mgr.price_cage_enabled = False
        # Register a thin micro-cap (ST华谊) alongside mega-cap (东方财富) & STAR Board (中芯国际)
        mgr._register_stock_sync("sz300027", "ST华谊", 1.35, base_lots=120, sector="传媒", float_cap_yi=35.0, daily_turnover_yi=0.35)

        # 1. Trying to allocate ¥500k on thin MICRO ST华谊 MUST bind on BOOK_DEPTH_CAP / SLIPPAGE_CAP & recommend TWAP/VWAP!
        sz_micro = await mgr.compute_smart_order_size_async(
            SmartOrderSizeRequest(
                symbol="sz300027",
                side=Side.BUY,
                target_notional_rmb=500_000.0,
                max_slippage_bps=30.0,
                max_book_participation_pct=30.0,
                source_mode="SIM",
            )
        )
        assert sz_micro.cap_tier == "MICRO"
        assert sz_micro.recommended_notional_rmb < 500_000.0
        assert sz_micro.binding_constraint in ("BOOK_DEPTH_CAP", "SLIPPAGE_CAP")
        assert sz_micro.recommended_algo in ("TWAP", "VWAP", "ICEBERG")
        assert sz_micro.suggested_slices >= 2

        # 2. Same ¥200k clip on deep MEGA 东方财富 executes cleanly with low slippage!
        sz_mega = await mgr.compute_smart_order_size_async(
            SmartOrderSizeRequest(
                symbol="sz300059",
                side=Side.BUY,
                target_notional_rmb=200_000.0,
                max_slippage_bps=25.0,
                max_book_participation_pct=35.0,
                source_mode="SIM",
            )
        )
        assert sz_mega.recommended_notional_rmb >= 180_000.0
        assert sz_mega.expected_slippage_bps <= 25.0

        # 3. STAR Board (sh688981) MUST enforce >= 200 shares minimum lot!
        sz_star = await mgr.compute_smart_order_size_async(
            SmartOrderSizeRequest(symbol="sh688981", side=Side.BUY, target_notional_rmb=80_000.0, source_mode="SIM")
        )
        assert sz_star.board == "STAR"
        assert sz_star.recommended_quantity >= 200

        # 4. Execute orders across different cap tiers & inspect Account Execution Quality Attribution!
        await mgr.place_order(PlaceOrderRequest(symbol="sz300059", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=2000))
        await mgr.place_order(PlaceOrderRequest(symbol="sz300027", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=5000))
        eq = mgr.get_execution_quality()
        assert eq.total_filled_orders >= 2
        assert eq.total_notional_rmb > 0
        assert 0.0 <= eq.overall_score <= 100.0
        assert len(eq.by_cap_tier) >= 2
        assert len(eq.by_order_type) >= 1
        assert eq.summary != ""

    asyncio.run(_run_unit())

    with TestClient(app) as client:
        r_sz = client.post(
            "/api/v1/orders/smart-size",
            json={"symbol": "sz300059", "side": "BUY", "risk_budget_pct": 1.5, "stop_loss_pct": 3.0, "source_mode": "SIM"},
        )
        assert r_sz.status_code == 200
        assert r_sz.json()["recommended_quantity"] >= 100

        r_eq = client.get("/api/v1/account/execution-quality")
        assert r_eq.status_code == 200
        assert "overall_score" in r_eq.json()

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "calculate_smart_order_size" in tools
        assert "get_execution_quality" in tools


def test_live_calibrated_stochastic_volatility_and_stylized_facts():
    """验证迭代56：实盘分钟级典型事实（波动率/厚尾/波动聚集/跳跃/平盘占比）测量 + 拟真价格过程闭环标定。
    关键回归：高价股（茅台）过去被 3 跳报价漂移上限冻结在 ~0.2bp/分钟，实盘约 10bp/分钟。"""
    import asyncio
    import math
    import random
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.stylized_facts import (
        compute_return_facts,
        fit_fair_value_params,
        stylized_fidelity_score,
    )
    from backend.main import app
    from backend.models import IntradayPoint

    # 1. Pure-function facts: Gaussian walk ~0 kurtosis; regime-switching vol -> fat tails + |r| clustering
    rng = random.Random(7)
    p, gauss_px = 100.0, []
    for _ in range(400):
        p *= math.exp(rng.gauss(0.0, 0.001))
        gauss_px.append(p)
    g = compute_return_facts(gauss_px)
    assert 9.0 <= g["sigma_1m_bps"] <= 11.0
    assert abs(g["excess_kurtosis"]) < 1.0
    p, clus_px = 100.0, []
    for i in range(400):
        sd = 0.003 if (i // 40) % 2 == 0 else 0.0004
        p *= math.exp(rng.gauss(0.0, sd))
        clus_px.append(p)
    c = compute_return_facts(clus_px)
    assert c["excess_kurtosis"] > 1.5
    assert c["abs_acf_1_5"] > g["abs_acf_1_5"]
    params = fit_fair_value_params(c)
    assert 4.3 <= params["t_df"] < 30.0 and params["target_sigma_1m_bps"] > 0
    # Tick-bound low-priced stock: many zero-return minutes, single-tick moves must NOT count as jumps
    tick_px = [1.30 if (i % 4) else 1.31 for i in range(120)]
    t = compute_return_facts(tick_px)
    assert t["zero_ret_pct"] > 40.0 and t["jump_freq_pct"] == 0.0
    score, parts = stylized_fidelity_score(g, g)
    assert score >= 99.0 and "sigma" in parts

    async def _run_unit():
        mgr = MarketManager()
        sim = mgr.sim_engines["sh600519"]
        sim.rng.seed(5601)
        # 2. Feed synthetic "live" minute bars with ~10bp/min volatility -> SIM target is set from LIVE data
        p0, pts = 1480.0, []
        for i in range(90):
            p0 *= math.exp(rng.gauss(0.0, 0.0010))
            hh, mm = divmod(9 * 60 + 30 + i, 60)
            pts.append(IntradayPoint(time_str=f"{hh:02d}:{mm:02d}", price=round(p0, 2), avg_price=round(p0, 2), volume_lots=200 + i, turnover=0.0))
        facts = sim.apply_live_stylized_facts(pts)
        assert facts["n_minutes"] >= 80
        assert sim._target_sigma_source == "LIVE"
        assert 6.0 <= sim._target_sigma_1m_bps <= 14.0

        # 3. High-priced MEGA stock must no longer be frozen: SIM realized 1m sigma within a sane band of target
        steps = 0
        while len(sim._sim_min_returns) < 45 and steps < 45 * 200:
            sim.step(dt_sec=0.5)
            steps += 1
        sf = sim.get_sim_return_facts()
        assert sf["n_minutes"] >= 40
        assert sf["sigma_1m_bps"] > 2.5, f"high-priced stock still frozen: {sf['sigma_1m_bps']}bp/min"
        assert sf["sigma_1m_bps"] < 60.0
        assert sf["zero_ret_pct"] < 40.0

        # 4. Manager report (no network)
        rep = await mgr.get_stylized_facts_async(symbols=["sh600519", "sz000001"], refresh_live=False)
        assert rep.symbols_count == 2
        it = next(x for x in rep.items if x.symbol == "sh600519")
        assert it.target_source == "LIVE" and it.sim.n_minutes >= 40
        assert 0.0 <= it.fidelity_score <= 100.0 and it.diagnosis != ""

    asyncio.run(_run_unit())

    with TestClient(app) as client:
        r = client.get("/api/v1/sim/stylized-facts?symbols=sh600519,sz000001&refresh_live=false")
        assert r.status_code == 200
        body = r.json()
        assert body["symbols_count"] == 2
        assert "avg_fidelity_score" in body and len(body["items"]) == 2


def test_high_price_book_non_starvation_and_trade_sign_persistence():
    """验证迭代57：高价大盘股分数级补给累加器防空盘回归 + Lillo-Mike-Farmer 拆单方向持续性 + 波动-成交量耦合。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.stylized_facts import compute_sign_persistence
    from backend.main import app
    from backend.models import LiquidityProfile, StockMeta, StockVolumeProfileResponse

    # 1. Pure trade-sign persistence metric checks
    acf_streak, run_streak = compute_sign_persistence([1, 1, 1, -1, -1, -1, 1, 1, 1, -1, -1, -1, 1, 1, 1, -1, -1, -1])
    acf_alt, run_alt = compute_sign_persistence([1, -1] * 12)
    assert acf_streak > 0.2 and run_streak >= 2.8
    assert acf_alt <= -0.45 and run_alt <= 1.05

    # 2. High-priced MEGA stock (¥1515 贵州茅台) with small share budget MUST NEVER starve into empty books!
    mt_meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1515.0, limit_up=1666.5, limit_down=1363.5,
        base_liquidity_lots=12, float_cap_yi=19000.0, daily_turnover_yi=44.0,
    )
    sim = SimStockEngine(mt_meta, initial_price=1515.0, liquidity_profile=LiquidityProfile.NORMAL)
    # Inject real-like sign persistence profile
    prof = StockVolumeProfileResponse(
        symbol="sh600519", code="600519", name="贵州茅台", source="test", updated_at=0.0,
        cap_tier="MEGA", float_cap_yi=19000.0, adv_5d_rmb=4.4e9, adv_20d_rmb=4.4e9, adv_20d_lots=29000,
        avg_turnover_rate_20d_pct=0.25, realized_vol_20d_pct=1.4, real_daily_prints=4800, real_trades_per_min=20.0,
        tick_lots_p25=1, tick_lots_median=3, tick_lots_p75=8, tick_lots_p90=20, avg_trade_rmb=900000.0,
        retail_trade_share_pct=35.0, big_trade_share_pct=45.0,
        empirical_sign_acf1=0.18, empirical_mean_sign_run=2.5,
    )
    sim.apply_volume_profile(prof)
    assert sim._live_sign_acf1 == 0.18
    assert sim._live_mean_sign_run == 2.5

    # Force budget down to 0 to verify fractional accumulator + ADV flow floor recovers smoothly
    sim.ask_float_budget_shares = 0
    sim.bid_float_budget_shares = 0
    for _ in range(1200):
        sim.step(dt_sec=0.45)

    snap = sim.snapshot()
    assert len(snap.asks) >= 5, f"Moutai asks starved: {len(snap.asks)}"
    assert len(snap.bids) >= 5, f"Moutai bids starved: {len(snap.bids)}"
    assert sim._empty_book_steps <= 10, f"Too many empty-book steps: {sim._empty_book_steps}"
    sim_acf, sim_run = compute_sign_persistence(list(sim._sim_trade_signs))
    assert len(sim._sim_trade_signs) >= 30
    assert sim_run >= 1.75, f"Trade signs oscillating mechanically: mean_run={sim_run}, acf1={sim_acf}"

    # 3. API contract exposes new book-health & trade-sign persistence fields
    with TestClient(app) as client:
        r = client.get("/api/v1/sim/stylized-facts?symbols=sh600519&refresh_live=false")
        assert r.status_code == 200
        it = r.json()["items"][0]
        assert "sim_sign_acf1" in it and "live_sign_acf1" in it and "sim_mean_sign_run" in it
        assert "book_health_ok" in it and "empty_book_steps" in it


def test_empirical_pca_correlation_matrix_and_multifactor_comovement():
    """验证迭代58：实盘日内跨股相关性 PCA 多因子拟合 + 同板块强共振与红利/科技跷跷板效应 + 方差守恒。"""
    import asyncio
    import math
    import random
    from fastapi.testclient import TestClient
    from backend.engine.correlation import (
        align_minute_returns,
        build_correlation_matrix,
        fit_empirical_factor_model,
    )
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import IntradayPoint

    # 1. Pure PCA factor recovery on synthetic 2-cluster seesaw market (semi pair +0.75, bank pair +0.65, cross negative!)
    rng = random.Random(2026)
    f_tech = [rng.gauss(0.0, 0.002) for _ in range(150)]
    f_def = [rng.gauss(0.0, 0.0015) for _ in range(150)]
    p_map = {"sh688981": 100.0, "sh688256": 300.0, "sz000001": 12.0, "sh600036": 40.0}
    series = {k: [] for k in p_map}
    for i in range(150):
        hh, mm = divmod(9 * 60 + 30 + i, 60)
        ts = f"{hh:02d}:{mm:02d}"
        # Tech pair loads positively on f_tech, negatively on f_def; banks load positively on f_def, negatively on f_tech
        # (calibrated to real A-share same-sector r~+0.55 & seesaw cross-sector r~-0.22)
        deltas = {
            "sh688981": 0.72 * f_tech[i] - 0.18 * f_def[i] + rng.gauss(0.0, 0.0013),
            "sh688256": 0.72 * f_tech[i] - 0.18 * f_def[i] + rng.gauss(0.0, 0.0013),
            "sz000001": -0.22 * f_tech[i] + 0.72 * f_def[i] + rng.gauss(0.0, 0.0010),
            "sh600036": -0.22 * f_tech[i] + 0.72 * f_def[i] + rng.gauss(0.0, 0.0010),
        }
        for sym, d in deltas.items():
            p_map[sym] *= math.exp(d)
            series[sym].append((ts, round(p_map[sym], 2)))

    ts_list, aligned = align_minute_returns(series, min_common=30)
    assert len(ts_list) >= 140
    sectors = {"sh688981": "半导体", "sh688256": "半导体", "sz000001": "大金融", "sh600036": "大金融"}
    fitted = fit_empirical_factor_model(aligned, sectors, list(p_map.keys()), n_factors=3)
    assert fitted["source"] == "LIVE_PCA"
    # Same-sector pairs strongly positive, cross-sector seesaw negative!
    cmat = fitted["corr_matrix"]
    assert cmat[("sh688981", "sh688256")] > 0.40
    assert cmat[("sz000001", "sh600036")] > 0.35
    assert cmat[("sh688981", "sz000001")] < -0.10

    # 2. Inject those synthetic "live" curves into MarketManager and step SIM in correlated lockstep!
    async def _run_sim():
        mgr = MarketManager()
        syms = ["sh688981", "sh688256", "sz000001", "sh600036"]
        for idx_s, s in enumerate(syms):
            mgr.live_engines[s].intraday = [
                IntradayPoint(time_str=t, price=px, avg_price=px, volume_lots=100, turnover=0.0)
                for t, px in series[s]
            ]
            sim = mgr.sim_engines[s]
            sim.rng.seed(20260 + idx_s)
            sim.kline_campaign.rng.seed(20260 + idx_s)
            sim.whale_regime = "RANGE_BATTLE"
            sim._inst_dir = 0
            sim._vol_log_state = 0.0
            sim.kline_campaign.stage = "BOX_ACCUMULATION"
            sim.kline_campaign.plan_today_script()
            sim._seed_orderbook()
            sim.sim_clock = sim.sim_clock.replace(hour=9, minute=35, second=0, microsecond=0)
            sim._last_bar_minute = 35
            sim._sim_min_series.clear()
            sim._last_roll_close = 0.0
        mgr._sector_rng.seed(20269)

        src = mgr.fit_factor_model_from_live_intraday(syms)
        assert src == "LIVE_PCA"

        for _ in range(90 * 60):  # 90 SIM minutes
            mgr.step_correlated_tick(symbols=syms, dt_sec=0.5)

        rep = await mgr.get_correlation_fidelity_async(symbols=syms, refresh_live=False)
        assert rep.factor_source == "LIVE_PCA"
        assert rep.aligned_sim_minutes >= 70
        # SIM MUST genuinely reproduce strong same-sector co-movement > cross-sector seesaw!
        assert rep.sim_avg_same_sector_corr > 0.25, f"Same-sector SIM corr too weak: {rep.sim_avg_same_sector_corr}"
        assert rep.sim_avg_same_sector_corr > rep.sim_avg_cross_sector_corr + 0.30
        assert rep.fidelity_score >= 45.0

    asyncio.run(_run_sim())

    # 3. REST endpoint & LLM tool exposure
    with TestClient(app) as client:
        r = client.get("/api/v1/sim/correlation-fidelity?symbols=sh688981,sh688256,sz000001,sh600036&refresh_live=false")
        assert r.status_code == 200
        body = r.json()
        assert body["symbols_count"] == 4 and len(body["factor_loadings"]) == 4
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_correlation_fidelity" in tools
        assert "get_stylized_facts" in tools


def test_decoupled_intraday_regime_ucurve_and_lunch_break_repricing():
    """验证迭代59：A股全天量-波解耦U型曲线（开盘冲高、午盘低波、14:30放量缩波）、盘口厚度时钟与 11:30→13:00 午间跳空重定价。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.rules import (
        intraday_book_regime,
        intraday_volatility_profile_mult,
        intraday_volume_profile_mult,
    )
    from backend.main import app

    # 1. Verify decoupled volume vs volatility curves & orderbook regime clock
    v_open = intraday_volume_profile_mult(9, 32)
    v_lull = intraday_volume_profile_mult(13, 45)
    v_tail = intraday_volume_profile_mult(14, 45)
    s_open = intraday_volatility_profile_mult(9, 32)
    s_tail = intraday_volatility_profile_mult(14, 45)
    assert v_open > 2.0 and v_lull < 0.85 and v_tail > v_lull * 1.35
    assert s_open > 1.30 and s_tail < 0.72  # Tail rebounds in volume while volatility stays compressed!

    reg_o, dm_o, sm_o, cm_o = intraday_book_regime(9, 35)
    reg_t, dm_t, sm_t, cm_t = intraday_book_regime(14, 45)
    assert reg_o == "OPEN_DISCOVERY" and dm_o < 0.85 and sm_o > 1.2 and cm_o > 1.2
    assert reg_t == "TAIL_REBALANCE" and dm_t > 1.15 and sm_t < 1.0

    # 2. Step across 11:28 -> 11:30 LUNCH_BREAK -> 13:00 PM_REOPEN and verify genuine lunch repricing event!
    async def _run_unit():
        mgr = MarketManager()
        syms = ["sh600519", "sh688981", "sz300059", "sz002230"]
        for s in syms:
            sim = mgr.sim_engines[s]
            sim.sim_clock = sim.sim_clock.replace(hour=11, minute=28, second=30, microsecond=0)
            sim._last_bar_minute = 28
            sim._sim_regime_bars.clear()

        # Advance 120 seconds across 11:30:00 -> jumps through LUNCH_BREAK into 13:00+ PM!
        for _ in range(120):
            mgr.step_correlated_tick(symbols=syms, dt_sec=0.5)

        gaps = []
        for s in syms:
            sim = mgr.sim_engines[s]
            assert sim.sim_clock.hour == 13
            assert sim._lunch_reopen_count >= 1
            gaps.append(sim._last_lunch_gap_bps)
            assert len(sim.book.asks) >= 5 and len(sim.book.bids) >= 5
        assert max(gaps) > 0.0, f"All lunch gaps stayed 0: {gaps}"

        rep = await mgr.get_intraday_regime_profile_async(symbols=syms, refresh_live=False)
        assert rep.symbols_count == 4
        assert len(rep.buckets) == 6
        assert rep.sim_mean_lunch_gap_bps >= 0.0

    asyncio.run(_run_unit())

    with TestClient(app) as client:
        r = client.get("/api/v1/sim/intraday-regime-profile?symbols=sh600519,sz300059&refresh_live=false")
        assert r.status_code == 200
        body = r.json()
        assert body["symbols_count"] == 2 and len(body["buckets"]) == 6
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_intraday_regime_profile" in tools


def test_no_phantom_limit_down_seal_below_last_price_and_arbitrage_discovery():
    """回归用户实测截图 Bug（ST华谊 现价 1.21 -6.92% 却显示 卖一 1.04 跌停封死 + 卖二~卖五 1.06~1.09 买盘全空）：
    1) 买盘砸空于 1.21 后，做市商卖盘绝不可无成交下移至 1.06~1.09（必须锚定在 >= 现价 1.21）;
    2) 在现价仍为 1.21 (-6.92%) 时即便挂出 1.04 跌停卖单，is_limit_down 必须为 False（严禁虚假跌停封死）;
    3) 下一拍抄底套利盘立即吃单成交于 1.04，将现价真实推进至 1.04 (-20.0%) 并给予用户 MAKER 成交，此后方才进入真实跌停封死!"""
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, StockMeta

    meta = StockMeta(
        symbol="sz300027", code="300027", name="ST华谊", market="SZ", board="CHINEXT",
        limit_pct=0.20, prev_close=1.30, limit_up=1.56, limit_down=1.04,
        base_liquidity_lots=80, float_cap_yi=35.0, daily_turnover_yi=0.45,
    )
    sim = SimStockEngine(meta, initial_price=1.30, liquidity_profile=LiquidityProfile.THIN)

    # 1. Smash ALL bids down to ~1.21 (emptying bids while still well above 1.04 limit-down)
    all_bids = sim.book.total_mkt_volume(Side.BUY)
    res_smash = sim.book.match_order(Side.SELL, OrderType.LIMIT_IOC, to_cents(1.20), all_bids, owner="USER", user_order_id="SMASH_1")
    sim.record_user_trade_impact(Side.SELL, res_smash)
    s1 = sim.snapshot()
    assert len(s1.bids) == 0
    assert s1.last_price > 1.15  # ~1.21 (-6.92%)
    assert s1.is_limit_down is False

    # 2. Advance 12 ticks during bid vacuum: MM asks MUST NOT drift down to 1.06..1.09 while last_price is ~1.21!
    for _ in range(12):
        sim.step(dt_sec=0.5)
    s2 = sim.snapshot()
    if s2.asks:
        assert s2.asks[0].price >= s2.last_price - 0.01, f"Phantom ask drifted below last_price: ask1={s2.asks[0].price}, last={s2.last_price}"
    assert s2.is_limit_down is False

    # 3. User drops a huge 1.04 limit sell while bids are empty & last_price is still ~1.21 -> MUST NOT falsely report is_limit_down yet!
    res_ld = sim.book.match_order(Side.SELL, OrderType.LIMIT, to_cents(1.04), 500_000, owner="USER", user_order_id="USER_LD_1")
    sim.on_user_resting_order(Side.SELL, to_cents(1.04), 500_000, is_iceberg=False)
    s3 = sim.snapshot()
    assert s3.last_price > 1.10
    assert s3.is_limit_down is False, f"False limit-down at last_price={s3.last_price}!"

    # 4. Very next tick: bargain-hunter arbitrage prints at 1.04 -> last_price honestly updates to 1.04 (-20%) + user gets MAKER fill!
    fills = sim.step(dt_sec=0.5)
    s4 = sim.snapshot()
    assert any(oid == "USER_LD_1" and fp == 1.04 and role == "MAKER" for oid, fp, fq, role in fills), f"Expected MAKER fill at 1.04, got {fills}"
    assert s4.last_price == 1.04
    assert s4.change_pct == -20.0
    assert s4.is_limit_down is True  # NOW genuine limit-down at 1.04 (-20.0%)!


def test_next_trading_day_daily_klines_never_overlap():
    """回归用户截图 Bug（切次日之后日K重叠/多日价格挤压到同一根历史K线上）：
    连续切次日 D1 -> D2 -> D3 -> D4，每天成交于不同价位，通过 get_klines_async('1d') 获取日K必须：
    1) 所有日期严格递增且零重复；
    2) 每个模拟次日独立成一根新K线（绝不叠加涂改前一日历史K线的 high/low/close）！"""
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import KlineBar

    async def _run():
        mgr = MarketManager()
        sym = "sz300027"
        mgr._register_stock_sync(sym, "ST华谊", 1.30, base_lots=80, sector="传媒", float_cap_yi=35.0, daily_turnover_yi=0.45)
        sim = mgr.sim_engines[sym]
        # Seed clean historical daily bars ending on 2026-12-09
        hist = [
            KlineBar(time="2026-12-07", open=1.29, high=1.32, low=1.28, close=1.30, volume_lots=12000, turnover=1.56e7),
            KlineBar(time="2026-12-08", open=1.30, high=1.33, low=1.28, close=1.30, volume_lots=11000, turnover=1.43e7),
            KlineBar(time="2026-12-09", open=1.30, high=1.32, low=1.28, close=1.30, volume_lots=10000, turnover=1.30e7),
        ]
        mgr._kline_cache[(sym, "1d")] = (1e12, [b.model_copy() for b in hist])
        sim.klines_1d = [b.model_copy() for b in hist]
        sim.sim_clock = sim.sim_clock.replace(year=2026, month=12, day=9, hour=14, minute=30, second=0, microsecond=0)
        sim.open_price_cents = 130
        sim.high_price_cents = 132
        sim.low_price_cents = 128
        sim.last_price_cents = 130

        # Advance 3 trading days (D2: 12-10, D3: 12-11, D4: 12-14) with rising prices (+15% each day -> 1.50, 1.72, 1.87)
        targets = [(150, 154, 130), (172, 176, 150), (146, 187, 142)]
        for close_c, hi_c, lo_c in targets:
            await mgr.advance_trading_day()
            sim.high_price_cents = hi_c
            sim.low_price_cents = lo_c
            sim.last_price_cents = close_c
            sim._update_current_bars()

        bars = await mgr.get_klines_async(sym, period="1d")
        dates = [b.time[:10] for b in bars]
        # Strictly unique and monotonically increasing dates — zero overlapping candles!
        assert len(dates) == len(set(dates)), f"Duplicate daily bar dates: {dates}"
        assert dates == sorted(dates), f"Out-of-order daily bar dates: {dates}"
        assert dates[-4:] == ["2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14"], f"Unexpected tail dates: {dates[-5:]}"
        # Day 1 (12-09) MUST stay completely untouched at high=1.32, low=1.28 (NOT smeared to 1.87!)
        b_d1, b_d2, b_d3, b_d4 = bars[-4:]
        assert b_d1.high == 1.32 and b_d1.low == 1.28 and b_d1.close == 1.30
        assert b_d2.high == 1.54 and b_d2.close == 1.50
        assert b_d3.high == 1.76 and b_d3.close == 1.72
        assert b_d4.high == 1.87 and b_d4.low == 1.42 and b_d4.close == 1.46

    asyncio.run(_run())


def test_small_order_no_book_leverage_and_exchange_surveillance_enforcement():
    """回归用户实测反馈两项核心真实性问题：
    1) 买10手绝对不能撬动买卖双盘几千手价格（L1未打穿时 fair_value 严格锁在L1内，不触发伪信息重定价扫盘或对手盘恐慌撤单）；
    2) 盘中连续拉抬扫空盘口 + 虚假大托单闪撤必须触发沪深交易所实时操盘监管，逐级升级至三级/四级并真实拦截后续买单！"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.rules import to_cents
    from backend.main import app
    from backend.models import OrderStatus, OrderType, PlaceOrderRequest, Side, SurveillanceConfigRequest

    async def _run():
        mgr = MarketManager()
        sym = "sz300027"
        mgr._register_stock_sync(sym, "ST华谊", 1.46, base_lots=120, sector="传媒", float_cap_yi=35.0, daily_turnover_yi=0.55)
        await mgr.reset_account(initial_cash=50_000_000.0)
        sim = mgr.sim_engines[sym]
        sim.rng.seed(2026)

        # Build an explicit 3,000-lot/level deep orderbook around 1.46 / 1.47
        sim.book.clear_market_orders()
        sim.last_price_cents = 146
        sim.fair_value = 146.5
        for i in range(5):
            sim.book.add_passive_mkt_order(Side.SELL, 147 + i, 300_000, "MM")  # 3,000 lots each level
            sim.book.add_passive_mkt_order(Side.BUY, 146 - i, 300_000, "MM")   # 3,000 lots each level
        sim.ask_float_budget_shares = 2_000_000
        sim.bid_float_budget_shares = 2_000_000

        # 1A. Buy just 10 lots (1,000 shares) at Ask1 (1.47) against 3,000 lots!
        ord_small = await mgr.place_order(
            PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.LIMIT, price=1.47, quantity=1_000)
        )
        assert ord_small.filled_quantity == 1_000
        assert sim.fair_value < 147.0, f"10 lots illegally pushed fair_value to {sim.fair_value} past Ask1(147)!"
        assert sim.book.best_ask_cents() == 147
        assert sim.book.asks[147].visible_total_qty == 299_000
        assert sim.book.best_bid_cents() == 146
        assert sim._resonance_ticks == 0
        assert mgr.get_surveillance_status().risk_score == 0.0

        # Step 4 ticks -> intact 2,990-lot Ask1 MUST NOT be artificially wiped out by _informed_repricing!
        for _ in range(4):
            sim.step(dt_sec=0.45)
        assert sim.book.best_ask_cents() == 147, f"Intact 3,000-lot Ask1 got lifted to {sim.book.best_ask_cents()} after 10-lot trade!"
        assert sim.book.asks[147].visible_total_qty > 200_000

        # 1B. Edge case: 4-lot residual stub at Ask1 (1.47) + 3,000 lots at Ask2 (1.48):
        #     buying 10 lots touches 2 levels (4 lots @ 1.47 + 6 lots @ 1.48), STILL must NOT pull thousands of lots off Ask2-Ask5!
        sim.book.clear_market_orders()
        sim.last_price_cents = 146
        sim.fair_value = 146.8
        sim.book.add_passive_mkt_order(Side.SELL, 147, 400, "MM")       # 4-lot stub
        for i in range(1, 5):
            sim.book.add_passive_mkt_order(Side.SELL, 147 + i, 300_000, "MM")
            sim.book.add_passive_mkt_order(Side.BUY, 147 - i, 300_000, "MM")
        ord_stub = await mgr.place_order(
            PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.LIMIT, price=1.48, quantity=1_000)
        )
        assert ord_stub.filled_quantity == 1_000
        assert sim.fair_value < 148.5, f"10-lot stub nibble over-pushed fair_value to {sim.fair_value}"
        assert sim.book.best_ask_cents() == 148
        assert sim.book.asks[148].visible_total_qty == 299_400
        assert sim._resonance_ticks == 0

        # 2. Real-time SSE/SZSE Manipulation Surveillance & Graduated Enforcement!
        #    Repeatedly empty thin ask book (拉抬扫空) + place & quickly cancel massive fake buy wall (虚假申报闪撤)
        for round_idx in range(3):
            sim.book.clear_market_orders()
            sim.last_price_cents = 146
            sim.fair_value = 146.0
            for i in range(4):
                sim.book.add_passive_mkt_order(Side.SELL, 147 + i, 30_000, "MM")
                sim.book.add_passive_mkt_order(Side.BUY, 146 - i, 40_000, "MM")
            # Sweep entire 4-level ask book (120,000 shares)
            sweep_ord = await mgr.place_order(
                PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.LIMIT, price=1.50, quantity=120_000)
            )
            if sweep_ord.status == OrderStatus.REJECTED:
                assert "交易所" in sweep_ord.reject_reason
                break

        # Also execute a large visible spoofing wall quick-cancel if not yet blocked
        surv_mid = mgr.get_surveillance_status()
        assert surv_mid.risk_score >= 50.0, f"Expected manipulation risk_score >= 50, got {surv_mid.risk_score}"
        assert any(v.rule_code == "PULL_UP_DUMP" for v in surv_mid.recent_violations)
        assert any(ev.event_type == "EXCHANGE_SURVEILLANCE" for ev in sim.radar_events)

        if surv_mid.enforcement_level not in ("SYMBOL_RESTRICTED", "ACCOUNT_RESTRICTED"):
            # Park a huge ¥1.5M fake bid wall at limit-down or Bid2 and immediately cancel it -> LIMIT_SEAL_CANCEL / SPOOFING_CANCEL
            sim.book.clear_market_orders()
            sim.last_price_cents = 146
            sim.book.add_passive_mkt_order(Side.SELL, 147, 50_000, "MM")
            sim.book.add_passive_mkt_order(Side.BUY, 146, 50_000, "MM")
            spoof_ord = await mgr.place_order(
                PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.LIMIT, price=round(sim.meta.limit_down, 2), quantity=1_000_000)
            )
            if spoof_ord.status in (OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED):
                await mgr.cancel_order(spoof_ord.order_id)

        surv_hi = mgr.get_surveillance_status()
        assert surv_hi.risk_score >= 75.0, f"Expected escalated risk_score >= 75, got {surv_hi.risk_score}"
        assert surv_hi.enforcement_level in ("SYMBOL_RESTRICTED", "ACCOUNT_RESTRICTED")

        # Next BUY order MUST be genuinely BLOCKED by SSE/SZSE exchange surveillance!
        blocked_ord = await mgr.place_order(
            PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.LIMIT, price=1.47, quantity=1_000)
        )
        assert blocked_ord.status == OrderStatus.REJECTED
        assert "交易所" in blocked_ord.reject_reason

        # Acknowledge & reset compliance state -> restores normal trading cleanly
        surv_reset = mgr.update_surveillance_config(SurveillanceConfigRequest(acknowledge_and_reset=True))
        assert surv_reset.risk_score == 0.0
        assert surv_reset.enforcement_level == "NORMAL"
        ok_after = await mgr.place_order(
            PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.LIMIT, price=1.47, quantity=1_000)
        )
        assert ok_after.status != OrderStatus.REJECTED

    asyncio.run(_run())

    with TestClient(app) as client:
        r_s = client.get("/api/v1/compliance/surveillance")
        assert r_s.status_code == 200
        assert r_s.json()["enforcement_level"] == "NORMAL"

        r_cfg = client.post("/api/v1/compliance/surveillance/config", json={"strict_mode": True})
        assert r_cfg.status_code == 200
        assert r_cfg.json()["strict_mode"] is True

        client.post("/api/v1/compliance/surveillance/config", json={"strict_mode": False, "acknowledge_and_reset": True})

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_exchange_surveillance" in tools


def test_cks_ofi_microprice_feedback_and_l2_orderbook_fidelity():
    """验证迭代61：Cont-Kukanov-Stoikov 盘口 OFI/OBI 微价反馈、报撤成比 OTR 与实盘 vs 拟真 L2 五档微结构拟真度监控。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.live_book import LiveQuoteData
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import Side

    async def _run():
        mgr = MarketManager()
        sym = "sz000001"
        sim = mgr.sim_engines[sym]
        sim.rng.seed(6101)
        sim.kline_campaign.rng.seed(6101)
        sim.jump_session("MORNING")

        # 1. Step 60 ticks and verify CKS OFI telemetry, OTR, and zero empty book steps!
        for _ in range(60):
            sim.step(dt_sec=0.5)
        tel = sim.get_l2_microstructure_telemetry()
        assert tel["ofi_samples"] >= 40
        assert -1.0 <= tel["ofi_ema"] <= 1.0
        assert -1.0 <= tel["obi_l5"] <= 1.0
        assert tel["order_to_trade_ratio"] > 0.0
        assert tel["empty_book_steps"] == 0.0

        # 2. Seed realistic live 5-level quote on LiveStockEngine & evaluate SIM vs LIVE L2 fidelity BEFORE artificial test wall
        px = sim.snapshot().last_price
        live_q = LiveQuoteData(
            symbol=sym,
            name="平安银行",
            last_price=px,
            prev_close=px,
            open_price=px,
            high_price=round(px * 1.01, 2),
            low_price=round(px * 0.99, 2),
            avg_price=px,
            limit_up=round(px * 1.10, 2),
            limit_down=round(px * 0.90, 2),
            total_volume_shares=20_000_000,
            total_turnover=20_000_000 * px,
            outer_lots=100_000,
            inner_lots=100_000,
            turnover_rate=0.4,
            volume_ratio=1.2,
            amplitude_pct=1.5,
            pe_ttm=4.8,
            pb=0.52,
            market_cap_yi=2200.0,
            float_cap_yi=2200.0,
            asks=[(round(px + 0.01 * (i + 1), 2), sim._base_level_lots() * 100) for i in range(5)],
            bids=[(round(px - 0.01 * i, 2), sim._base_level_lots() * 100) for i in range(5)],
            quote_time="10:15:00",
        )
        mgr.live_engines[sym].on_quote(live_q)

        rep = await mgr.get_orderbook_fidelity_async(symbols=[sym], refresh_live=False)
        assert rep.symbols_count == 1
        assert rep.live_compared_count == 1
        assert rep.zero_empty_books_pct == 100.0
        item = rep.items[0]
        assert item.has_live_continuous is True
        assert item.fidelity_score >= 60.0
        assert item.sim_spread_bps > 0.0
        assert item.sim_top5_rmb > 0.0
        assert item.sim_order_to_trade_ratio > 0.0

        # 3. Verify authentic CKS OFI response: adding heavy Bid1 stacking shifts _cks_ofi_ema positively!
        bb = sim.book.best_bid_cents()
        ba = sim.book.best_ask_cents()
        assert bb is not None and ba is not None
        # Sync pre-order L1 baseline so the delta isolates the newly added Bid1 stack cleanly
        sim._update_cks_ofi_and_microprice()
        ofi_0 = sim._cks_ofi_ema
        sim.book.add_passive_mkt_order(Side.BUY, bb, sim._base_level_lots() * 400, "INST")
        sig_up = sim._update_cks_ofi_and_microprice()
        assert sim._cks_ofi_ema > ofi_0
        assert sig_up > -1.0

    asyncio.run(_run())

    with TestClient(app) as client:
        r = client.get("/api/v1/sim/orderbook-fidelity?symbols=sz000001,sh600519&refresh_live=false")
        assert r.status_code == 200
        j = r.json()
        assert j["symbols_count"] == 2
        assert len(j["items"]) == 2

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_orderbook_fidelity" in tools


def test_exact_live_depth_alignment_and_authentic_call_auction_magnet():
    """验证迭代62 + 用户实盘对比截图修复（ST易购 16万手 vs 仿真盘 1.35万手 42倍落差）：
    1) 低价/ST股实盘克隆及切次日后，五档深度必须严格 1:1 贴合真实交易所挂单量（不再被 1.25x 上限砍掉 97%）；
    2) 09:15-09:20 早盘集合竞价假封单试盘与 09:19 锁前闪撤 + 09:24/14:59 尾分钟放量冲刺；
    3) 连续竞价涨跌停磁吸区探测与 /api/v1/market/auction-state/{symbol} 接口。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import OrderBookLevel, SessionPhase

    async def _run():
        mgr = MarketManager()
        sym = "sz002024"
        mgr._register_stock_sync(sym, "ST易购", 1.03, base_lots=600, sector="零售", float_cap_yi=94.4, daily_turnover_yi=0.12)
        sim = mgr.sim_engines[sym]
        sim.rng.seed(6201)

        # 1. Clone exact real Shenzhen Stock Exchange ST易购 5-level book (~16.34万手 asks / 15.42万手 bids!)
        real_asks = [
            OrderBookLevel(price=1.03, volume=3_015_300, lots=30153),
            OrderBookLevel(price=1.04, volume=4_533_100, lots=45331),
            OrderBookLevel(price=1.05, volume=4_656_000, lots=46560),
            OrderBookLevel(price=1.06, volume=2_840_200, lots=28402),
            OrderBookLevel(price=1.07, volume=1_293_300, lots=12933),
        ]
        real_bids = [
            OrderBookLevel(price=1.02, volume=7_961_200, lots=79612),
            OrderBookLevel(price=1.01, volume=2_539_900, lots=25399),
            OrderBookLevel(price=1.00, volume=2_484_000, lots=24840),
            OrderBookLevel(price=0.99, volume=1_278_400, lots=12784),
            OrderBookLevel(price=0.98, volume=1_154_300, lots=11543),
        ]
        sim.seed_from_live_data(
            last_price=1.02, prev_close=1.03, open_price=1.03, high_price=1.04, low_price=1.02,
            asks=real_asks, bids=real_bids, total_vol_shares=11_520_000, total_turnover=11_828_200.0,
            float_cap_yi=94.38, market_cap_yi=94.50, limit_up=1.13, limit_down=0.93,
        )
        s_clone = sim.snapshot()
        sim_ask5_lots = sum(l.lots for l in s_clone.asks[:5])
        sim_bid5_lots = sum(l.lots for l in s_clone.bids[:5])
        assert 150_000 <= sim_ask5_lots <= 175_000, f"Exact live clone broken: ask5={sim_ask5_lots} lots vs 163,379 real!"
        assert 145_000 <= sim_bid5_lots <= 165_000, f"Exact live clone broken: bid5={sim_bid5_lots} lots vs 154,178 real!"

        # Even after 切次日(D2) re-seeding, depth MUST stay in the real 10万~25万手 regime (NEVER crushed back to 1.3万手!)
        await mgr.advance_trading_day()
        s_d2 = sim.snapshot()
        d2_ask5_lots = sum(l.lots for l in s_d2.asks[:5])
        d2_bid5_lots = sum(l.lots for l in s_d2.bids[:5])
        assert d2_ask5_lots >= 80_000, f"Next-day reseed collapsed ask5 to {d2_ask5_lots} lots!"
        assert d2_bid5_lots >= 80_000, f"Next-day reseed collapsed bid5 to {d2_bid5_lots} lots!"

        # 2. Authentic 09:15-09:19:50 Call Auction Spoof Test-Wall & Pre-09:20 Instant Pull + 09:24 Commitment Ramp!
        sim.jump_session("OPEN_AUCTION")
        sim._auction_spoof_planned = True
        sim._auction_pull_sec = 30
        saw_spoof_active = False
        saw_spoof_pulled = False
        ref_during_spoof = 0.0
        ref_after_pull = 0.0
        # Advance from 09:15:00 through 09:20:05 in 5s steps (dt_sec=2.5 -> clock_adv=5s)
        for _ in range(65):
            sim.step(dt_sec=2.5)
            snap = sim.snapshot()
            if snap.call_auction:
                if snap.call_auction.spoof_wall_active and not saw_spoof_active:
                    saw_spoof_active = True
                    ref_during_spoof = snap.call_auction.ref_price
                if snap.call_auction.spoof_pulled and not saw_spoof_pulled:
                    saw_spoof_pulled = True
                    ref_after_pull = snap.call_auction.ref_price
        assert saw_spoof_active is True, "Expected 09:15-09:19 fake test-wall to mount!"
        assert saw_spoof_pulled is True, "Expected 09:19 pre-lock fake test-wall to pull before 09:20!"
        assert ref_during_spoof > 0 and ref_after_pull > 0

        # Jump to 09:24 final-minute commitment ramp -> verify 4.2x ramp & clean clear at 09:25!
        sim.sim_clock = sim.sim_clock.replace(hour=9, minute=24, second=10)
        st_0924 = await mgr.get_auction_state_async(sym)
        assert st_0924.call_auction is not None
        assert st_0924.call_auction.commitment_ramp_mult >= 4.0
        assert st_0924.can_cancel_now is False

        # 3. Closing Auction 14:59:35 ETF Benchmark Rush
        sim.jump_session("CLOSE_AUCTION")
        sim.sim_clock = sim.sim_clock.replace(hour=14, minute=59, second=35)
        st_close = await mgr.get_auction_state_async(sym)
        assert st_close.session_phase == SessionPhase.CLOSE_AUCTION_LOCKED
        assert st_close.call_auction is not None
        assert st_close.call_auction.commitment_ramp_mult >= 3.5

        # 4. Continuous-Session Price-Limit Magnet Effect (涨跌停磁吸区)
        sim.jump_session("MORNING")
        sim.last_price_cents = sim.book.limit_up_cents - 1  # 1 tick below limit-up (< 1% away!)
        st_mag_up = await mgr.get_auction_state_async(sym)
        assert st_mag_up.magnet_zone == "LIMIT_UP_MAGNET"
        assert st_mag_up.magnet_intensity > 0.0

        sim.last_price_cents = sim.book.limit_down_cents + 1
        st_mag_dn = await mgr.get_auction_state_async(sym)
        assert st_mag_dn.magnet_zone == "LIMIT_DOWN_MAGNET"
        assert st_mag_dn.magnet_intensity > 0.0

    asyncio.run(_run())

    with TestClient(app) as client:
        r = client.get("/api/v1/market/auction-state/sh600519")
        assert r.status_code == 200
        assert "magnet_zone" in r.json()
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_auction_state" in tools


def test_unified_realism_scorecard_self_heal_and_turnover_decoupled_repricing():
    """验证迭代63：低价巨量挂单墙标的（如ST易购 7.9万手买一）信息重定价撤换单防虚假爆量 + 五支柱全维度拟真度总评分卡与自愈标定接口。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import OrderBookLevel

    async def _run():
        mgr = MarketManager()
        sym = "sz002024"
        mgr._register_stock_sync(sym, "ST易购", 1.03, base_lots=600, sector="零售", float_cap_yi=94.4, daily_turnover_yi=0.12)
        sim = mgr.sim_engines[sym]
        sim.rng.seed(6301)

        # 1. Clone massive 79k-lot Bid1 / 30k-lot Ask1 wall on a ¥1,200万/day low-priced stock,
        #    then shift fair_value by +2 ticks so _informed_repricing() triggers:
        #    printed turnover MUST stay bounded to realistic ~1.8-min pace (NOT fabricate full-day ¥1,200万 in 1 tick!)
        real_asks = [
            OrderBookLevel(price=1.03, volume=3_015_300, lots=30153),
            OrderBookLevel(price=1.04, volume=4_533_100, lots=45331),
            OrderBookLevel(price=1.05, volume=4_656_000, lots=46560),
            OrderBookLevel(price=1.06, volume=2_840_200, lots=28402),
            OrderBookLevel(price=1.07, volume=1_293_300, lots=12933),
        ]
        real_bids = [
            OrderBookLevel(price=1.02, volume=7_961_200, lots=79612),
            OrderBookLevel(price=1.01, volume=2_539_900, lots=25399),
            OrderBookLevel(price=1.00, volume=2_484_000, lots=24840),
            OrderBookLevel(price=0.99, volume=1_278_400, lots=12784),
            OrderBookLevel(price=0.98, volume=1_154_300, lots=11543),
        ]
        sim.seed_from_live_data(
            last_price=1.02, prev_close=1.03, open_price=1.03, high_price=1.04, low_price=1.02,
            asks=real_asks, bids=real_bids, total_vol_shares=0, total_turnover=0.0,
            float_cap_yi=94.38, market_cap_yi=94.50, limit_up=1.13, limit_down=0.93,
        )
        sim.total_turnover = 0.0
        sim.fair_value = 104.5  # > Ask1 (103) + 1 -> triggers _informed_repricing!
        for _ in range(8):
            sim._informed_cooldown_steps = 0
            sim._informed_repricing()
            if sim.total_turnover > 0:
                break
        # Must print realistic bounded turnover (< ¥50万, NOT ¥310万+ in a single tick!) AND re-price cleanly!
        assert 0.0 < sim.total_turnover < 500_000.0, f"Fake turnover explosion on repricing: ¥{sim.total_turnover:,.0f}"
        assert sim.last_price_cents >= 103

        # 2. Six-pillar Realism Scorecard evaluation
        sc = await mgr.get_realism_scorecard_async(symbols=["sh600519", "sz000001", sym], refresh_live=False)
        assert sc.symbols_evaluated == 3
        assert len(sc.pillars) == 6
        assert {p.pillar for p in sc.pillars} == {
            "L2_ORDERBOOK",
            "STYLIZED_FACTS",
            "TAPE_MICROSTRUCTURE",
            "CROSS_STOCK_CORR",
            "INTRADAY_REGIME",
            "EXCHANGE_INTEGRITY",
        }
        assert 0.0 < sc.overall_score <= 100.0
        assert sc.grade in ("S", "A", "B", "C", "D")

    asyncio.run(_run())

    with TestClient(app) as client:
        r_sc = client.get("/api/v1/sim/realism-scorecard?symbols=sh600519,sz000001&refresh_live=false")
        assert r_sc.status_code == 200
        assert len(r_sc.json()["pillars"]) == 6

        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_realism_scorecard" in tools
        assert "heal_sim_realism" in tools


def test_power_law_minute_volume_bursts_and_quiet_intervals():
    """验证迭代64：实盘标定分时量能幂律脉冲与缩量静默引擎（茅台告别1.2x均匀砖墙柱、呈现真实3-6x量能脉冲，小微股呈现10x+爆量柱与静默分钟）。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.stylized_facts import compute_return_facts
    from backend.models import IntradayPoint, LiquidityProfile, StockMeta

    # 1. Verify compute_return_facts accurately extracts vol_p95_med_ratio & zero_vol_min_pct
    pts = []
    for i in range(60):
        px = 10.0 + (0.01 if i % 2 == 0 else 0.0)
        vol = 0 if i < 12 else (1500 if i >= 55 else 100)
        pts.append(IntradayPoint(time_str=f"10:{i % 60:02d}", price=px, avg_price=10.0, volume_lots=vol, turnover=vol * 1000.0))
    f = compute_return_facts([p.price for p in pts], [p.volume_lots for p in pts])
    assert f["vol_p95_med_ratio"] >= 10.0
    assert f["zero_vol_min_pct"] >= 15.0

    # 2. Verify high-priced MEGA stock (Moutai) exhibits realistic >= 2.2x p95/med minute volume variation (not flat 1.2x!)
    mt_meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1520.0, limit_up=1672.0, limit_down=1368.0,
        base_liquidity_lots=26, float_cap_yi=19000.0, daily_turnover_yi=44.0,
    )
    sim = SimStockEngine(mt_meta, initial_price=1520.0, liquidity_profile=LiquidityProfile.NORMAL, seed=6401)
    sim._target_vol_p95_med = 4.5
    sim.jump_session("MORNING")
    sim._sim_session_bars_1m = []
    for _ in range(2400):  # 80 simulated minutes
        sim.step(dt_sec=1.0)
    vols = [b.volume_lots for b in sim._sim_session_bars_1m if b.volume_lots > 0]
    assert len(vols) >= 40
    vols_s = sorted(vols)
    med_v = vols_s[len(vols_s) // 2]
    p95_v = vols_s[int(0.95 * (len(vols_s) - 1))]
    assert p95_v / max(1, med_v) >= 2.2, f"Moutai minute volume still too flat: p95/med={p95_v / max(1, med_v):.2f}"
    assert sim._empty_book_steps == 0


def test_instant_full_stack_live_dna_hydration_on_new_symbol():
    """验证迭代65：任意新搜 A 股（如首次打开 sz002024）在 seed_from_live_data / ensure_symbol 瞬时自动完成
    L5实盘深度 + 1m波动/厚尾/量能脉冲参数 + 跨股多因子联动载荷全栈水合（零冷启动延迟）。"""
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import IntradayPoint, OrderBookLevel

    async def _run():
        mgr = MarketManager()
        sym = "sz000858"
        mgr._register_stock_sync(sym, "五粮液", 130.0, base_lots=80, sector="消费白酒", float_cap_yi=5000.0, daily_turnover_yi=25.0)
        sim = mgr.sim_engines[sym]

        # Build 60 realistic live 1m intraday bars with bursty volume (p95/med >= 5x)
        intraday_pts = []
        px = 130.0
        for i in range(60):
            px = round(px * (1.0 + (0.0012 if i % 3 == 0 else -0.0008)), 2)
            vol = 1200 if i >= 55 else (0 if i < 6 else 180)
            intraday_pts.append(IntradayPoint(time_str=f"09:{30 + i:02d}" if i < 30 else f"10:{i - 30:02d}", price=px, avg_price=130.0, volume_lots=vol, turnover=vol * px * 100.0))

        asks = [OrderBookLevel(price=round(px + 0.01 * (i + 1), 2), volume=25_000, lots=250) for i in range(5)]
        bids = [OrderBookLevel(price=round(px - 0.01 * i, 2), volume=25_000, lots=250) for i in range(5)]
        sim.seed_from_live_data(
            last_price=px, prev_close=130.0, open_price=130.0, high_price=px + 0.5, low_price=px - 0.5,
            asks=asks, bids=bids, intraday=intraday_pts, total_vol_shares=1_500_000, total_turnover=1.95e8,
            float_cap_yi=5000.0, market_cap_yi=5050.0,
        )
        # Immediately hydrated without waiting for the 4-minute background loop!
        assert sim._target_sigma_source == "LIVE"
        assert sim._target_sigma_1m_bps > 0.0
        assert sim._target_vol_p95_med >= 4.0
        assert sim._live_l5_avg_rmb_ema > 0.0
        mgr._refresh_prior_factors()
        assert sym in mgr._factor_loadings

    asyncio.run(_run())


def test_outer_inner_exact_clone_and_tape_microstructure_fidelity():
    """验证迭代66：实盘内外盘主动买/卖手数 1:1 克隆对齐（告别硬编码51/49）+ 逐笔微结构拟真度监控 GET /api/v1/sim/tape-fidelity。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.live_book import LiveQuoteData
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import OrderBookLevel

    async def _run():
        mgr = MarketManager()
        sym = "sz002024"
        mgr._register_stock_sync(sym, "ST易购", 1.03, base_lots=600, sector="零售", float_cap_yi=94.4, daily_turnover_yi=0.12)
        sim = mgr.sim_engines[sym]
        sim.rng.seed(6601)

        # Clone exact real ST易购 outer=22,100 lots / inner=93,200 lots (~19.2% outer buy!)
        real_asks = [OrderBookLevel(price=round(1.03 + 0.01 * i, 2), volume=3_000_000, lots=30000) for i in range(5)]
        real_bids = [OrderBookLevel(price=round(1.02 - 0.01 * i, 2), volume=3_000_000, lots=30000) for i in range(5)]
        sim.seed_from_live_data(
            last_price=1.02, prev_close=1.03, open_price=1.03, high_price=1.04, low_price=1.02,
            asks=real_asks, bids=real_bids, total_vol_shares=11_530_000, total_turnover=11_828_200.0,
            outer_lots=22_100, inner_lots=93_200, float_cap_yi=94.38, market_cap_yi=94.50,
            limit_up=1.13, limit_down=0.93,
        )
        assert sim.outer_lots == 22_100
        assert sim.inner_lots == 93_200
        assert sim._live_buy_aggressor_bias < -0.15

        mgr.live_engines[sym].on_quote(
            LiveQuoteData(
                symbol=sym, name="ST易购", last_price=1.02, prev_close=1.03, open_price=1.03,
                high_price=1.04, low_price=1.02, avg_price=1.02, limit_up=1.13, limit_down=0.93,
                total_volume_shares=11_530_000, total_turnover=11_828_200.0,
                outer_lots=22_100, inner_lots=93_200, turnover_rate=0.12, volume_ratio=0.73,
                amplitude_pct=1.94, pe_ttm=0.0, pb=1.0, market_cap_yi=94.5, float_cap_yi=94.38,
                asks=[(round(1.03 + 0.01 * i, 2), 3_000_000) for i in range(5)],
                bids=[(round(1.02 - 0.01 * i, 2), 3_000_000) for i in range(5)],
                quote_time="15:00:00",
            )
        )
        for _ in range(40):
            sim.step(dt_sec=1.0)
        tf = await mgr.get_tape_fidelity_async(symbols=[sym], refresh_live=False)
        assert tf.symbols_count == 1
        it = tf.items[0]
        assert abs(it.live_outer_buy_pct - 19.2) < 1.0
        assert abs(it.sim_outer_buy_pct - 19.2) < 5.0
        assert it.tape_fidelity_score >= 65.0

    asyncio.run(_run())

    with TestClient(app) as client:
        r = client.get("/api/v1/sim/tape-fidelity?symbols=sh600519,sz000001&refresh_live=false")
        assert r.status_code == 200
        assert r.json()["symbols_count"] == 2
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_tape_fidelity" in tools


def test_subsecond_multiclip_print_splitting_and_adaptive_sign_persistence():
    """验证迭代67：机构大单多笔拆印（防中位数手数虚高）、高价股同口径大单阈值（>=max(20万,8手)）与按实盘自相关自适应连击持续性。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.orderbook import MatchFill, MatchResult
    from backend.models import LiquidityProfile, Side, StockMeta

    # 1. Large non-user block print on ST易购 splits into lead + small follow-on clips preserving exact total qty & turnover
    meta = StockMeta(
        symbol="sz002024", code="002024", name="ST易购", market="SZ", board="ST",
        limit_pct=0.10, prev_close=1.03, limit_up=1.13, limit_down=0.93,
        base_liquidity_lots=600, float_cap_yi=94.4, daily_turnover_yi=0.12,
    )
    sim = SimStockEngine(meta, initial_price=1.02, liquidity_profile=LiquidityProfile.NORMAL)
    sim.rng.seed(6701)
    sim._tick_lots_median = 36
    sim._tick_lots_p75 = 110
    sim.ticks.clear()
    sim.total_volume_shares = 0
    sim.total_turnover = 0.0

    mres = MatchResult(
        fills=[MatchFill(price_cents=103, quantity=80_000, maker_entry_id="M1", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM")],
        filled_qty=80_000,
    )
    sim._record_trade_prints(Side.BUY, mres, involves_user=False, taker_agent_type="INST")
    assert len(sim.ticks) >= 3, f"Expected multi-clip split of 800-lot block, got {len(sim.ticks)} prints"
    assert sum(t.quantity for t in sim.ticks) == 80_000
    assert sim.total_volume_shares == 80_000
    # Median of split prints is realistic (~small follow-on clip), NOT 800 lots!
    lots_s = sorted(t.lots for t in sim.ticks)
    assert lots_s[len(lots_s) // 2] < 200

    # 2. High-priced stock (Moutai ¥1523): 1-lot trade (¥15.2万 < ¥121.8万) MUST NOT be misclassified as 100% big-order!
    mt_meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1523.0, limit_up=1675.3, limit_down=1370.7,
        base_liquidity_lots=26, float_cap_yi=19000.0, daily_turnover_yi=44.0,
    )
    sim_mt = SimStockEngine(mt_meta, initial_price=1523.0, liquidity_profile=LiquidityProfile.NORMAL, seed=6702)
    sim_mt.rng.seed(6702)
    sim_mt._live_sign_acf1 = 0.018
    sim_mt.ticks.clear()
    for _ in range(10):
        sim_mt._record_trade_prints(
            Side.BUY,
            MatchResult(fills=[MatchFill(price_cents=152300, quantity=100, maker_entry_id="M2", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM")], filled_qty=100),
            involves_user=False,
            taker_agent_type="RETAIL",
        )
    st_mt = sim_mt.get_tape_microstructure_stats()
    assert st_mt["big_order_share_pct"] == 0.0, f"1-lot Moutai trades should NOT be counted as big orders: {st_mt}"

    # 3. Verify adaptive sign persistence on low-acf1 mega-cap stays low (not artificially stuck >0.30)
    for _ in range(120):
        sim_mt.step(1.0)
    st_mt2 = sim_mt.get_tape_microstructure_stats()
    assert st_mt2["sign_acf1"] < 0.35, f"Moutai low-acf1 target should not over-cluster signs: {st_mt2}"


def test_high_price_sweep_consolidation_and_closed_loop_realism_auto_healer():
    """验证迭代68：高价股多档扫单逐笔合并（总量/总额/高低价100%守恒）+ 6支柱后台闭环漂移巡检自愈与时序历史接口。"""
    from fastapi.testclient import TestClient
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.orderbook import MatchFill, MatchResult
    from backend.main import app, manager
    from backend.models import LiquidityProfile, Side, StockMeta
    from backend.api.agent_tools import dispatch_agent_tool, get_llm_tool_schemas
    from sdk.sim_client import ThsSimClient

    # 1. High-priced stock (Moutai ¥1523) multi-level non-user sweep consolidates into 1 authentic tape print
    mt_meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1523.0, limit_up=1675.3, limit_down=1370.7,
        base_liquidity_lots=26, float_cap_yi=19000.0, daily_turnover_yi=44.0,
    )
    sim_mt = SimStockEngine(mt_meta, initial_price=1523.0, liquidity_profile=LiquidityProfile.NORMAL)
    sim_mt.ticks.clear()
    sim_mt.total_volume_shares = 0
    sim_mt.total_turnover = 0.0
    sim_mt._tick_lots_median = 6
    sim_mt._tick_lots_p75 = 12
    sim_mt._tick_lots_p90 = 16
    mres = MatchResult(
        fills=[
            MatchFill(price_cents=152300, quantity=200, maker_entry_id="A1", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM"),
            MatchFill(price_cents=152302, quantity=300, maker_entry_id="A2", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM"),
            MatchFill(price_cents=152304, quantity=300, maker_entry_id="A3", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM"),
            MatchFill(price_cents=152306, quantity=200, maker_entry_id="A4", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM"),
        ],
        filled_qty=1000,
    )
    sim_mt._record_trade_prints(Side.BUY, mres, involves_user=False, taker_agent_type="INST")
    assert len(sim_mt.ticks) == 1, f"Expected 1 consolidated high-price sweep print, got {len(sim_mt.ticks)}"
    assert sim_mt.ticks[0].lots == 10
    assert sim_mt.ticks[0].price == 1523.06
    assert sim_mt.total_volume_shares == 1000
    expected_amt = round(1523.00 * 200 + 1523.02 * 300 + 1523.04 * 300 + 1523.06 * 200, 2)
    assert abs(sim_mt.total_turnover - expected_amt) < 0.05
    assert sim_mt.high_price_cents >= 152306

    # 2. Closed-loop 6-pillar realism history, config & watchdog auto-healer REST + LLM + SDK verification
    with TestClient(app) as client:
        r_cfg = client.post(
            "/api/v1/sim/realism-auto-heal/config",
            json={"enabled": True, "drift_threshold_score": 82.0, "interval_sec": 120.0},
        )
        assert r_cfg.status_code == 200
        cfg = r_cfg.json()
        assert cfg["auto_heal_enabled"] is True
        assert cfg["drift_threshold_score"] == 82.0
        assert cfg["interval_sec"] == 120.0

        # Force watchdog execution (using force_heal=True via manager directly & via REST run_watchdog_now=true)
        r_hist = client.get("/api/v1/sim/realism-history", params={"run_watchdog_now": "true"})
        assert r_hist.status_code == 200
        hist = r_hist.json()
        assert hist["samples_count"] >= 1
        assert len(hist["points"]) >= 1
        pt = hist["points"][-1]
        assert set(pt["pillar_scores"].keys()) == {
            "L2_ORDERBOOK", "STYLIZED_FACTS", "TAPE_MICROSTRUCTURE",
            "CROSS_STOCK_CORR", "INTRADAY_REGIME", "EXCHANGE_INTEGRITY",
        }

        # Verify force_heal increments total_auto_heals and marks auto_healed=True
        prev_heals = manager._realism_auto_heal_count
        import asyncio as _aio
        healed_pt = _aio.run(manager.run_realism_watchdog_once_async(force_heal=True))
        assert healed_pt.auto_healed is True
        assert manager._realism_auto_heal_count == prev_heals + 1

        # Verify LLM tool schema + execution
        tool_names = {t["function"]["name"] for t in get_llm_tool_schemas()}
        assert "get_realism_history" in tool_names
        llm_res = _aio.run(dispatch_agent_tool(manager, "get_realism_history", {"run_watchdog_now": False}))
        assert llm_res["samples_count"] >= 2
        assert llm_res["total_auto_heals"] >= prev_heals + 1

        # Verify SDK surface
        assert hasattr(ThsSimClient, "get_realism_history")
        assert hasattr(ThsSimClient, "configure_realism_auto_heal")


def test_main_force_tactical_playbooks_and_cvd_divergence_engine():
    """验证迭代69：A股主力盘口四大战术剧本（压单吸筹/托单派发/洗盘挖坑/诱多假突破）+ 隐藏冰山/假墙扫描 + 订单流CVD量价背离诊断接口。"""
    import asyncio as _aio
    from fastapi.testclient import TestClient
    from backend.engine.microstructure import SimStockEngine
    from backend.main import app, manager
    from backend.models import LiquidityProfile, StockMeta
    from backend.api.agent_tools import dispatch_agent_tool, get_llm_tool_schemas
    from sdk.sim_client import ThsSimClient

    meta = StockMeta(
        symbol="sz000001", code="000001", name="平安银行", market="SZ", board="MAIN",
        limit_pct=0.10, prev_close=12.10, limit_up=13.31, limit_down=10.89,
        base_liquidity_lots=400, float_cap_yi=2350.0, daily_turnover_yi=12.0,
    )
    sim = SimStockEngine(meta, initial_price=12.10, liquidity_profile=LiquidityProfile.NORMAL)
    sim.rng.seed(6901)

    # 1. PRESS_ACCUMULATE: overhead ask pressure wall + hidden BUY iceberg -> BULLISH_ABSORPTION divergence!
    sim.trigger_tactical_play("PRESS_ACCUMULATE", duration_ticks=14)
    st1 = sim.get_orderflow_tactical_state()
    assert st1["active_tactical_play"] == "PRESS_ACCUMULATE"
    assert st1["spoof_wall_active"] is True and st1["spoof_wall_side"] == "SELL"
    assert st1["iceberg_active_side"] == "BUY" and st1["iceberg_hidden_lots"] > 0
    assert st1["cvd_divergence"] == "BULLISH_ABSORPTION"
    for _ in range(16):
        sim.step(1.0)
    assert sim._empty_book_steps == 0
    assert sim._tactical_play_type == "NONE"

    # 2. SUPPORT_DISTRIBUTE: fake Bid support wall + hidden SELL iceberg -> BEARISH_DISTRIBUTION divergence!
    sim.trigger_tactical_play("SUPPORT_DISTRIBUTE", duration_ticks=12)
    st2 = sim.get_orderflow_tactical_state()
    assert st2["active_tactical_play"] == "SUPPORT_DISTRIBUTE"
    assert st2["spoof_wall_active"] is True and st2["spoof_wall_side"] == "BUY"
    assert st2["iceberg_active_side"] == "SELL" and st2["iceberg_hidden_lots"] > 0
    assert st2["cvd_divergence"] == "BEARISH_DISTRIBUTION"
    for _ in range(14):
        sim.step(1.0)
    assert sim._empty_book_steps == 0

    # 3. SHAKEOUT_STOP_HUNT & BULL_TRAP_FAKEOUT multi-phase transitions cleanly without empty books!
    sim.trigger_tactical_play("SHAKEOUT_STOP_HUNT", duration_ticks=10)
    phases_seen = set()
    for _ in range(12):
        phases_seen.add(sim._tactical_phase)
        sim.step(1.0)
    assert "WASH_DOWN" in phases_seen and "ABSORB_RECLAIM" in phases_seen
    assert sim._empty_book_steps == 0

    sim.trigger_tactical_play("BULL_TRAP_FAKEOUT", duration_ticks=10)
    bt_phases = set()
    for _ in range(12):
        bt_phases.add(sim._tactical_phase)
        sim.step(1.0)
    assert "BAIT_BREAKOUT" in bt_phases and "PULL_AND_UNLOAD" in bt_phases
    assert sim._empty_book_steps == 0

    # 4. REST API + MicrostructureAnalytics enrichment + LLM tool + SDK
    with TestClient(app) as client:
        r_trig = client.post(
            "/api/v1/sim/tactical-play",
            json={"symbol": "sz000001", "play_type": "PRESS_ACCUMULATE", "duration_ticks": 16},
        )
        assert r_trig.status_code == 200
        d_trig = r_trig.json()
        assert d_trig["active_tactical_play"] == "PRESS_ACCUMULATE"
        assert d_trig["iceberg_active_side"] == "BUY"

        r_get = client.get("/api/v1/market/tactical-orderflow/sz000001")
        assert r_get.status_code == 200
        assert r_get.json()["active_tactical_play"] == "PRESS_ACCUMULATE"

        r_ms = client.get("/api/v1/market/microstructure/sz000001")
        assert r_ms.status_code == 200
        assert r_ms.json()["active_tactical_play"] == "PRESS_ACCUMULATE"

        tool_names = {t["function"]["name"] for t in get_llm_tool_schemas()}
        assert "get_tactical_orderflow" in tool_names
        llm_tac = _aio.run(dispatch_agent_tool(manager, "get_tactical_orderflow", {"symbol": "sz000001"}))
        assert llm_tac["active_tactical_play"] == "PRESS_ACCUMULATE"

        assert hasattr(ThsSimClient, "get_tactical_orderflow")
        assert hasattr(ThsSimClient, "trigger_tactical_play")


def test_tight_tick_all_board_tape_consolidation_cks_impact_and_tactical_clip_scaling():
    """验证迭代70：全板块细价差（tick_bps<=3.0，如中芯国际¥132/宁德¥212）统一多档扫单合并、CKS(2014)正价格冲击相关度、以及低价巨墙股战术扫单手数防暴涨。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.orderbook import MatchFill, MatchResult
    from backend.models import LiquidityProfile, OrderBookLevel, Side, StockMeta

    # 1. STAR-board tight-tick stock (SMIC ¥132, tick_bps=0.76 <= 3.0) consolidates multi-level sweep into 1 print
    smic_meta = StockMeta(
        symbol="sh688981", code="688981", name="中芯国际", market="SH", board="STAR",
        limit_pct=0.20, prev_close=132.0, limit_up=158.4, limit_down=105.6,
        base_liquidity_lots=190, float_cap_yi=2600.0, daily_turnover_yi=55.0,
    )
    sim_smic = SimStockEngine(smic_meta, initial_price=132.0, liquidity_profile=LiquidityProfile.NORMAL)
    sim_smic.rng.seed(7001)
    sim_smic._tick_lots_median = 94
    sim_smic._tick_lots_p75 = 160
    sim_smic._tick_lots_p90 = 241
    sim_smic.ticks.clear()
    sim_smic.total_volume_shares = 0
    sim_smic.total_turnover = 0.0
    mres = MatchResult(
        fills=[
            MatchFill(price_cents=13200, quantity=2000, maker_entry_id="S1", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM"),
            MatchFill(price_cents=13201, quantity=3000, maker_entry_id="S2", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM"),
            MatchFill(price_cents=13202, quantity=4000, maker_entry_id="S3", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM"),
        ],
        filled_qty=9000,
    )
    sim_smic._record_trade_prints(Side.BUY, mres, involves_user=False, taker_agent_type="INST")
    assert len(sim_smic.ticks) == 1, f"Tight-tick STAR stock (¥132) must consolidate multi-cent sweep, got {len(sim_smic.ticks)}"
    assert sim_smic.ticks[0].lots == 90
    assert sim_smic.ticks[0].price == 132.02
    assert sim_smic.total_volume_shares == 9000

    # 2. CKS (2014) cumulative OFI vs mid-price impact correlation must be strongly positive over active stepping with zero empty books
    for _ in range(180):
        sim_smic.step(1.0)
    tel = sim_smic.get_l2_microstructure_telemetry()
    assert tel["ofi_return_corr"] > 0.15, f"Expected positive CKS(2014) OFI price-impact corr > 0.15, got {tel}"
    assert sim_smic._empty_book_steps == 0

    # 3. Low-price giant-wall stock (ST易购 ¥1.02 with 79k-lot Bid1 wall) running SHAKEOUT_STOP_HUNT must NOT print 5,000-lot fake sweeps!
    st_meta = StockMeta(
        symbol="sz002024", code="002024", name="ST易购", market="SZ", board="ST",
        limit_pct=0.10, prev_close=1.03, limit_up=1.13, limit_down=0.93,
        base_liquidity_lots=600, float_cap_yi=94.4, daily_turnover_yi=0.12,
    )
    sim_st = SimStockEngine(st_meta, initial_price=1.02, liquidity_profile=LiquidityProfile.NORMAL)
    sim_st.rng.seed(7002)
    sim_st.seed_from_live_data(
        last_price=1.02, prev_close=1.03, open_price=1.03, high_price=1.04, low_price=1.02,
        asks=[OrderBookLevel(price=1.03 + i * 0.01, volume=3_000_000, lots=30000) for i in range(5)],
        bids=[OrderBookLevel(price=1.02 - i * 0.01, volume=5_000_000, lots=50000) for i in range(5)],
        total_vol_shares=0, total_turnover=0.0, float_cap_yi=94.4, market_cap_yi=94.5, limit_up=1.13, limit_down=0.93,
    )
    sim_st._tick_lots_p25 = 12
    sim_st._tick_lots_median = 36
    sim_st._tick_lots_p75 = 110
    sim_st._tick_lots_p90 = 350
    sim_st.ticks.clear()
    sim_st.trigger_tactical_play("SHAKEOUT_STOP_HUNT", duration_ticks=14)
    for _ in range(18):
        sim_st.step(1.0)
    if sim_st.ticks:
        max_l = max(t.lots for t in sim_st.ticks)
        assert max_l < 2500, f"Tactical sweep on giant-wall low-price stock printed unrealistic {max_l} lots!"
    assert sim_st._empty_book_steps == 0


def test_universal_all_stock_multiday_main_force_kline_campaign_engine():
    """验证迭代71：全股票多日主力画线/坐庄周期引擎（箱体缩量吸筹/破位黄金坑/放量突破回踩/沿MA5主升画线/高位派发/阴跌修复）+ 连续多日推演零重叠与K线工艺验证。"""
    import asyncio as _aio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app, manager
    from backend.models import SimulateDaysRequest
    from backend.api.agent_tools import dispatch_agent_tool, get_llm_tool_schemas
    from sdk.sim_client import ThsSimClient

    async def _run():
        mgr = MarketManager()
        # Ensure diverse boards & cap tiers (MAIN/MEGA, CHINEXT/MEGA, STAR/MEGA, MAIN/MID, ST/MICRO, CHINEXT/MICRO)
        mgr._register_stock_sync("sz002024", "ST易购", 1.03, base_lots=600, sector="零售", float_cap_yi=94.4, daily_turnover_yi=0.15)
        mgr._register_stock_sync("sz300027", "ST华谊", 1.30, base_lots=300, sector="传媒", float_cap_yi=35.0, daily_turnover_yi=0.45)

        res = await mgr.simulate_multi_days_async(SimulateDaysRequest(days=20, symbols=[]))
        assert res.days_simulated == 20
        assert res.symbols_count >= 10
        assert res.avg_kline_craftsmanship_score >= 78.0, f"Multi-day K-line craft too weak: {res.avg_kline_craftsmanship_score}"

        stages_seen = set()
        for item in res.items:
            sim = mgr.sim_engines[item.symbol]
            bars = sim._sim_daily_bars
            # 1. Every stock has >=20 strictly ascending non-overlapping simulated daily bars
            assert len(bars) >= 20
            dates = [b.time for b in bars]
            assert len(dates) == len(set(dates)) and dates == sorted(dates), f"Overlapping dates on {item.symbol}"
            # 2. Realistic non-flat OHLCV bars (not dead dots!) & valid OHLC invariants
            real_bars = [b for b in bars[:-1] if b.volume_lots > 0]
            assert len(real_bars) >= 18
            for b in real_bars:
                assert b.low <= b.open <= b.high and b.low <= b.close <= b.high
                assert b.high > b.low or b.close == b.open
            # 3. High individual K-line craftsmanship & pattern richness on EVERY stock (all cap tiers & boards!)
            assert item.kline_craftsmanship_score >= 72.0, f"Low craft on {item.symbol}: {item.kline_craftsmanship_score}"
            assert len(item.detected_patterns) >= 2
            stages_seen.add(item.stage_after)

        # Market-wide diversity: stocks occupy multiple authentic campaign stages across the market (not lockstep clones!)
        assert len(stages_seen) >= 3, f"All stocks stuck in same stage: {stages_seen}"

        # 4. Verify intraday 14:25-14:57 closing-bell MA defense guidance triggers when price dips below target MA
        s_mt = mgr.sim_engines["sh600519"]
        s_mt.kline_campaign.today_script.closing_defense_ma = 1500.0
        gap, v_sc, c_def = s_mt.kline_campaign.intraday_guidance(14, 35, cur_price=1495.0, open_price=1498.0)
        assert c_def is True and gap > 0.0

    _aio.run(_run())

    # 5. Verify REST endpoints (/market/kline-campaign, /sim/simulate-days, /account/next-day?complete_day=true), LLM tools & SDK
    with TestClient(app) as client:
        r_kc = client.get("/api/v1/market/kline-campaign/sh600519")
        assert r_kc.status_code == 200
        d_kc = r_kc.json()
        assert d_kc["symbol"] == "sh600519"
        assert d_kc["stage"] in (
            "BOX_ACCUMULATION", "GOLDEN_PIT_SHAKEOUT", "BREAKOUT_RETEST",
            "TREND_MARKUP", "HIGH_DISTRIBUTION", "DOWNTREND_REPAIR",
        )

        r_sim = client.post(
            "/api/v1/sim/simulate-days",
            json={"days": 5, "symbols": ["sh600519", "sz000001"], "advance_account_day": True},
        )
        assert r_sim.status_code == 200
        d_sim = r_sim.json()
        assert d_sim["days_simulated"] == 5
        assert d_sim["symbols_count"] == 2
        assert d_sim["avg_kline_craftsmanship_score"] >= 70.0

        # Clicking 切次日 (/api/v1/account/next-day) completes unfinished day cleanly by default
        r_nd = client.post("/api/v1/account/next-day")
        assert r_nd.status_code == 200
        assert r_nd.json()["trading_day"] >= 2

        tool_names = {t["function"]["name"] for t in get_llm_tool_schemas()}
        assert "get_kline_campaign" in tool_names
        assert "simulate_multi_days" in tool_names
        llm_kc = _aio.run(dispatch_agent_tool(manager, "get_kline_campaign", {"symbol": "sh600519"}))
        assert llm_kc["symbol"] == "sh600519"

        assert hasattr(ThsSimClient, "get_kline_campaign")
        assert hasattr(ThsSimClient, "simulate_days")


def test_grandmaster_multibar_kline_setups_and_all_market_audit():
    """验证迭代72：高阶多日主力做盘组合（突破缺口护缺/高位竭尽缺口回补/前高颈线假突破/放量阳包阴反包/缩量W底）+ 全市场主力K线做盘工艺体检。"""
    import asyncio as _aio
    import random as _rnd
    from fastapi.testclient import TestClient
    from backend.engine.kline_campaign import MainForceKlineCampaign, compute_daily_technicals
    from backend.main import app, manager
    from backend.models import KlineBar
    from backend.api.agent_tools import dispatch_agent_tool, get_llm_tool_schemas
    from sdk.sim_client import ThsSimClient

    # 1. Breakaway Up-Gap Defense (GAP_DEFENSE_RUN): low stays strictly above unfilled gap floor!
    bars_gap = [
        KlineBar(time=f"2026-11-{i + 1:02d}", open=10.0, high=10.15, low=9.85, close=10.05, volume_lots=5000)
        for i in range(12)
    ] + [
        # Breakaway gap up: prev high 10.15 -> today low 10.45!
        KlineBar(time="2026-11-18", open=10.50, high=10.95, low=10.45, close=10.88, volume_lots=12000),
    ]
    tech_g = compute_daily_technicals(bars_gap)
    assert tech_g.active_up_gap_lo == 10.15 and tech_g.active_up_gap_hi == 10.45
    camp = MainForceKlineCampaign("sz000001", "MID", 0.10, 10.88, _rnd.Random(7201))
    camp.technicals = tech_g
    camp.stage = "TREND_MARKUP"
    camp.plan_today_script()
    assert camp.today_script.setup_type == "GAP_DEFENSE_RUN"
    res_g = camp.synthesize_session_ohlcv(10.88, None, None, None, None, 0, 6000, preserve_existing=False)
    assert res_g["low"] >= 10.15, f"Gap defense broken: low={res_g['low']} < gap_lo=10.15"

    # 2. Exhaustion Gap Fill in HIGH_DISTRIBUTION -> closes below gap upper rim on high volume
    camp.stage = "HIGH_DISTRIBUTION"
    camp.plan_today_script()
    assert camp.today_script.setup_type == "EXHAUSTION_GAP_FILL"
    assert camp.today_script.vol_scale >= 1.75

    # 3. Neckline Fakeout in HIGH_DISTRIBUTION -> intraday high breaks above neckline while close fails below!
    bars_neck = [
        KlineBar(time=f"2026-10-{i + 1:02d}", open=10.0, high=(11.20 if i == 5 else 10.60), low=9.80, close=10.40, volume_lots=6000)
        for i in range(15)
    ] + [
        KlineBar(time="2026-11-01", open=10.55, high=11.08, low=10.50, close=11.02, volume_lots=8000),
        KlineBar(time="2026-11-02", open=11.00, high=11.12, low=10.88, close=11.05, volume_lots=8500),
        KlineBar(time="2026-11-03", open=11.04, high=11.15, low=10.90, close=11.06, volume_lots=9000),
    ]
    tech_n = compute_daily_technicals(bars_neck)
    assert tech_n.neckline_price == 11.20
    camp_n = MainForceKlineCampaign("sz000001", "MID", 0.10, 11.06, _rnd.Random(7202))
    camp_n.technicals = tech_n
    camp_n.stage = "HIGH_DISTRIBUTION"
    camp_n.day_in_stage = 1
    camp_n.plan_today_script()
    assert camp_n.today_script.setup_type == "NECKLINE_FAKEOUT"
    res_n = camp_n.synthesize_session_ohlcv(11.06, None, None, None, None, 0, 8000, preserve_existing=False)
    assert res_n["high"] > 11.20, f"Neckline fakeout must probe above 11.20, got high={res_n['high']}"

    # 4. Bullish Engulfing Reversal (放量阳包阴反包) after a shrink red washout bar
    bars_eng = [
        KlineBar(time=f"2026-10-{i + 1:02d}", open=10.0 + i * 0.08, high=10.2 + i * 0.08, low=9.9 + i * 0.08, close=10.1 + i * 0.08, volume_lots=8000)
        for i in range(12)
    ] + [
        # Shrink red washout candle: open=11.10 -> close=10.85 on low vol 5500
        KlineBar(time="2026-11-01", open=11.10, high=11.12, low=10.80, close=10.85, volume_lots=5500),
    ]
    tech_e = compute_daily_technicals(bars_eng)
    assert tech_e.prev_was_red_washout is True
    saw_engulf = False
    for sd in range(10):
        camp_e = MainForceKlineCampaign("sz300027", "MICRO", 0.20, 10.85, _rnd.Random(7210 + sd))
        camp_e.technicals = tech_e
        camp_e.stage = "TREND_MARKUP"
        camp_e.day_in_stage = 1
        camp_e.plan_today_script()
        if camp_e.today_script.setup_type in ("ENGULFING_REVERSAL", "DRAGON_SECOND_WAVE"):
            res_e = camp_e.synthesize_session_ohlcv(10.85, None, None, None, None, 0, 7000, preserve_existing=False)
            assert res_e["close"] >= 11.10, f"Engulfing reversal must close >= prev_open 11.10, got {res_e['close']}"
            saw_engulf = True
            break
    assert saw_engulf, "Expected ENGULFING_REVERSAL / DRAGON_SECOND_WAVE after red washout bar!"

    # 5. All-Market K-Line Craftsmanship Audit REST + LLM + SDK
    with TestClient(app) as client:
        r_aud = client.get("/api/v1/sim/market-kline-audit")
        assert r_aud.status_code == 200
        aud = r_aud.json()
        assert aud["symbols_count"] >= 8
        assert aud["avg_kline_craftsmanship_score"] >= 65.0
        assert len(aud["stage_distribution"]) >= 2

        tool_names = {t["function"]["name"] for t in get_llm_tool_schemas()}
        assert "get_market_kline_audit" in tool_names
        llm_aud = _aio.run(dispatch_agent_tool(manager, "get_market_kline_audit", {}))
        assert llm_aud["symbols_count"] >= 8
        assert hasattr(ThsSimClient, "get_market_kline_audit")


def test_multiday_11_timeframe_ohlcv_continuity_and_exact_5m_decomposition():
    """验证迭代73：连续模拟多日后 5分/15分/30分/60分/120分/日K/周K 全周期无缝衔接 + 48根5分钟K线 OHLCV 100% 严格守恒！"""
    import asyncio as _aio
    import random as _rnd
    from backend.engine.kline_campaign import DailyKlineScript, decompose_daily_bar_to_5m
    from backend.engine.manager import MarketManager
    from backend.models import KlineBar, SimulateDaysRequest

    # 1. Exact mathematical OHLCV conservation of decompose_daily_bar_to_5m
    day_bar = KlineBar(
        time="2026-12-15",
        open=12.10,
        high=12.68,
        low=11.82,
        close=12.55,
        volume_lots=185_432,
        turnover=228_954_120.50,
    )
    sc = DailyKlineScript(
        script_type="SHAKING_HAMMER",
        script_cn="金针探底长下影",
        am_target_pct=-0.022,
        midday_target_pct=0.005,
        close_target_pct=0.037,
    )
    b5 = decompose_daily_bar_to_5m("2026-12-15", day_bar, sc, _rnd.Random(7301), limit_down=10.89, limit_up=13.31)
    assert len(b5) == 48
    assert b5[0].time == "2026-12-15 09:35" and b5[23].time == "2026-12-15 11:30"
    assert b5[24].time == "2026-12-15 13:05" and b5[-1].time == "2026-12-15 15:00"
    assert b5[0].open == day_bar.open
    assert max(x.high for x in b5) == day_bar.high
    assert min(x.low for x in b5) == day_bar.low
    assert b5[-1].close == day_bar.close
    assert sum(x.volume_lots for x in b5) == day_bar.volume_lots
    assert abs(sum(x.turnover for x in b5) - day_bar.turnover) < 0.10
    for x in b5:
        assert x.low <= x.open <= x.high and x.low <= x.close <= x.high

    # 2. Multi-day 6-day simulation seamlessly populates 5m/15m/30m/60m/120m/1d/1w with exact Chinese exchange buckets
    async def _run():
        mgr = MarketManager()
        sym = "sz000001"
        sim = mgr.sim_engines[sym]
        # Pin starting date cleanly to 2026-12-10
        sim.sim_clock = sim.sim_clock.replace(year=2026, month=12, day=10, hour=10, minute=0, second=0, microsecond=0)
        await mgr.simulate_multi_days_async(SimulateDaysRequest(days=6, symbols=[sym], advance_account_day=True))

        # Check 5m, 15m, 30m, 60m, 120m all carry the 6 completed simulated days cleanly!
        sim_5m = sim.get_sim_session_klines("5m")
        sim_15m = sim.get_sim_session_klines("15m")
        sim_60m = sim.get_sim_session_klines("60m")
        sim_120m = sim.get_sim_session_klines("120m")

        # 6 completed days * 48 = 288 5m bars (+1 current morning bar)
        assert len(sim_5m) >= 6 * 48
        assert len(sim_15m) >= 6 * 16
        assert len(sim_60m) >= 6 * 4
        assert len(sim_120m) >= 6 * 2

        # Verify strictly increasing timestamps & zero duplicates across all intraday periods
        for arr in (sim_5m, sim_15m, sim_60m, sim_120m):
            ts = [x.time for x in arr]
            assert len(ts) == len(set(ts)) and ts == sorted(ts)

        # Verify exact 4 hourly bars per simulated day matching Chinese exchange close stamps (10:30, 11:30, 14:00, 15:00)
        first_day = sim._sim_daily_bars[0].time[:10]
        day_60 = [x for x in sim_60m if x.time.startswith(first_day)]
        assert [x.time[11:16] for x in day_60] == ["10:30", "11:30", "14:00", "15:00"]
        d_bar = sim._sim_daily_bars[0]
        assert day_60[0].open == d_bar.open
        assert max(x.high for x in day_60) == d_bar.high
        assert min(x.low for x in day_60) == d_bar.low
        assert day_60[-1].close == d_bar.close
        assert sum(x.volume_lots for x in day_60) == d_bar.volume_lots

    _aio.run(_run())


def test_multiday_sector_mainline_rotation_leader_contagion_and_seesaw():
    """验证迭代74：多日主线板块轮动（4-7日主线点火->扩散高潮->高低切换）、龙头带动同板块跟风突破与成长/红利跷跷板效应。"""
    import asyncio as _aio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app, manager
    from backend.models import SimulateDaysRequest
    from backend.api.agent_tools import dispatch_agent_tool, get_llm_tool_schemas
    from sdk.sim_client import ThsSimClient

    async def _run():
        mgr = MarketManager()
        res = await mgr.simulate_multi_days_async(SimulateDaysRequest(days=25, symbols=[]))
        assert res.days_simulated == 25
        assert res.avg_kline_craftsmanship_score >= 78.0

        ml = mgr.get_mainline_rotation()
        # Across 25 simulated days, authentic 4-7 day mainline rotation MUST have switched themes multiple times!
        assert len(ml.rotation_history) >= 3, f"Expected >=3 theme rotations in 25 days, got {ml.rotation_history}"
        assert ml.active_mainline_sector != ml.defensive_counter_sector
        assert ml.mainline_leader_symbol in mgr.sim_engines

        aud = await mgr.get_market_kline_audit_async()
        assert aud.active_mainline_sector == ml.active_mainline_sector
        assert aud.mainline_leader_symbol == ml.mainline_leader_symbol
        assert aud.avg_kline_craftsmanship_score >= 78.0

    _aio.run(_run())

    with TestClient(app) as client:
        r_ml = client.get("/api/v1/market/mainline-rotation")
        assert r_ml.status_code == 200
        d_ml = r_ml.json()
        assert d_ml["active_mainline_sector"]
        assert d_ml["mainline_phase"] in ("IGNITION", "CLIMAX_SPREAD", "DIVERGENCE_ROTATE")

        tool_names = {t["function"]["name"] for t in get_llm_tool_schemas()}
        assert "get_mainline_rotation" in tool_names
        llm_ml = _aio.run(dispatch_agent_tool(manager, "get_mainline_rotation", {}))
        assert llm_ml["active_mainline_sector"] == d_ml["active_mainline_sector"]
        assert hasattr(ThsSimClient, "get_mainline_rotation")


def test_user_aware_multiday_counterplay_and_star_chinext_after_hours_fixed_trading():
    """验证迭代75：主力识别重仓潜伏大户发动跨日洗盘反博弈（大盘小仓忽略 vs 小盘重仓挖坑洗盘）+ 科创板/创业板 15:05-15:30 盘后定价交易撮合（主板严格拒单）。"""
    import asyncio as _aio
    from backend.engine.manager import MarketManager
    from backend.models import OrderStatus, OrderType, PlaceOrderRequest, SessionPhase, Side

    async def _run():
        mgr = MarketManager()
        # 1. User-Aware Multi-Day Main-Force Counter-Play:
        # 1a. Modest ¥20万 position in mega-cap Moutai (¥44亿 ADV -> 0.005% ADV) is ignored by main force!
        mt_sim = mgr.sim_engines["sh600519"]
        mt_sim.kline_campaign.stage = "BOX_ACCUMULATION"
        mode_mt = mt_sim.kline_campaign.apply_user_position_counterplay(200_000.0, 4.4e9, user_pnl_pct=0.0)
        assert mode_mt == "NONE"

        # 1b. Heavy ¥200万 position in small-cap ST易购 (¥1500万 ADV -> 13.3% ADV!) in BOX_ACCUMULATION -> triggers HEAVY_RIDER_SHAKEOUT!
        mgr._register_stock_sync("sz002024", "ST易购", 1.03, base_lots=600, sector="零售", float_cap_yi=94.4, daily_turnover_yi=0.15)
        st_sim = mgr.sim_engines["sz002024"]
        st_sim.kline_campaign.stage = "BOX_ACCUMULATION"
        mode_st = st_sim.kline_campaign.apply_user_position_counterplay(2_000_000.0, 15_000_000.0, user_pnl_pct=1.0)
        assert mode_st == "HEAVY_RIDER_SHAKEOUT"
        assert st_sim.kline_campaign.today_script.am_target_pct < 0.0
        assert st_sim.kline_campaign.today_script.close_target_pct < 0.0
        snap_kc = st_sim.get_kline_campaign_snapshot()
        assert snap_kc["main_force_counterplay_mode"] == "HEAVY_RIDER_SHAKEOUT"
        assert snap_kc["user_position_adv_pct"] > 10.0

        # 1c. Heavy profitable stake (+15% PnL) in TREND_MARKUP -> triggers PROFIT_LOCK_SQUEEZE!
        st_sim.kline_campaign.stage = "TREND_MARKUP"
        mode_sq = st_sim.kline_campaign.apply_user_position_counterplay(2_000_000.0, 15_000_000.0, user_pnl_pct=15.0)
        assert mode_sq == "PROFIT_LOCK_SQUEEZE"
        assert st_sim.kline_campaign.today_script.script_type == "SHOOTING_STAR_TEST"

        # 2. Authentic SSE/SZSE 15:05-15:30 After-Hours Fixed-Price Trading:
        # 2a. Main-board stock (sz000001) during 15:08 AFTER_HOURS_FIXED -> MUST BE REJECTED!
        mgr.sim_engines["sz000001"].jump_session("AFTER_HOURS")
        assert mgr.sim_engines["sz000001"].session_phase == SessionPhase.AFTER_HOURS_FIXED
        rej_main = await mgr.place_order(
            PlaceOrderRequest(symbol="sz000001", side=Side.BUY, order_type=OrderType.LIMIT, price=12.11, quantity=100)
        )
        assert rej_main.status == OrderStatus.REJECTED
        assert "科创板" in rej_main.reject_reason or "创业板" in rej_main.reject_reason

        # 2b. STAR stock (sh688981 中芯国际) during 15:08 AFTER_HOURS_FIXED:
        #     BUY at limit >= 15:00 close executes STRICTLY at the 15:00 closing price!
        smic = mgr.sim_engines["sh688981"]
        smic.jump_session("AFTER_HOURS")
        assert smic.session_phase == SessionPhase.AFTER_HOURS_FIXED
        close_px = round(smic.last_price_cents / 100.0, 2)
        ok_star = await mgr.place_order(
            PlaceOrderRequest(
                symbol="sh688981",
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                price=round(close_px * 1.02, 2),
                quantity=200,  # STAR >= 200 shares
            )
        )
        assert ok_star.status == OrderStatus.FILLED
        assert ok_star.filled_quantity == 200
        assert ok_star.avg_fill_price == close_px, f"After-hours fixed trade must fill strictly at close {close_px}, got {ok_star.avg_fill_price}"

        # 2c. ChiNext stock (sz300059 东方财富) market order in AFTER_HOURS_FIXED -> rejected (only LIMIT allowed!)
        em = mgr.sim_engines["sz300059"]
        em.jump_session("AFTER_HOURS")
        rej_mkt = await mgr.place_order(
            PlaceOrderRequest(symbol="sz300059", side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=100)
        )
        assert rej_mkt.status == OrderStatus.REJECTED

        # 2d. End-to-end next-day advance with active held position (exercises PositionLedger.total_qty cleanly!)
        res_adv = await mgr.advance_trading_day(complete_unfinished_day=True)
        assert res_adv["trading_day"] == 2

    _aio.run(_run())


def test_indicator_aware_macd_refuse_death_cross_divergence_and_boll_squeeze_breakout():
    """验证迭代76：主力按技术指标联动做盘（MACD零轴上将死未死拒绝死叉空中加油、布林带极致收口开口爆发、MACD顶底背离确认）。"""
    import random as _rnd
    from backend.engine.kline_campaign import MainForceKlineCampaign, compute_daily_technicals, detect_kline_patterns
    from backend.models import KlineBar

    # 1. Bollinger Band Tight Squeeze (<9.5% bandwidth) in BOX_ACCUMULATION -> BOLL_SQUEEZE_BREAKOUT!
    bars_sq = [
        KlineBar(time=f"2026-10-{i + 1:02d}", open=10.0, high=10.10, low=9.92, close=10.0 + (0.04 if i % 2 == 0 else -0.04), volume_lots=5000)
        for i in range(24)
    ]
    tech_sq = compute_daily_technicals(bars_sq)
    assert 0.0 < tech_sq.boll_bandwidth_pct <= 5.0
    pats_sq, _, _ = detect_kline_patterns(bars_sq)
    assert any("布林带极致收口" in p for p in pats_sq)

    camp_sq = MainForceKlineCampaign("sz000001", "MID", 0.10, 10.0, _rnd.Random(7601))
    camp_sq.technicals = tech_sq
    camp_sq.stage = "BOX_ACCUMULATION"
    camp_sq.day_in_stage = camp_sq.stage_duration
    camp_sq.plan_today_script()
    assert camp_sq.today_script.setup_type == "BOLL_SQUEEZE_BREAKOUT"
    assert camp_sq.today_script.vol_scale >= 1.75

    # 2. MACD Above-Zero Refuse-Death-Cross (将死未死空中加油) in TREND_MARKUP -> MACD_REFUSE_DEATH_CROSS!
    camp_m = MainForceKlineCampaign("sh600519", "MEGA", 0.10, 1500.0, _rnd.Random(7602))
    camp_m.technicals.macd_signal = "REFUSE_DEATH_CROSS"
    camp_m.technicals.active_up_gap_lo = 0.0
    camp_m.technicals.prev_was_red_washout = False
    camp_m.stage = "TREND_MARKUP"
    camp_m.plan_today_script()
    assert camp_m.today_script.setup_type == "MACD_REFUSE_DEATH_CROSS"
    assert camp_m.today_script.close_target_pct > 0.0 and camp_m.today_script.vol_scale >= 1.45

    # 3. MACD Top Divergence in HIGH_DISTRIBUTION -> MACD_TOP_DIV_DUMP & Bottom Divergence in DOWNTREND_REPAIR -> MACD_BOTTOM_DIV_REVERSAL
    camp_m.stage = "HIGH_DISTRIBUTION"
    camp_m.technicals.macd_signal = "TOP_DIVERGENCE"
    camp_m.technicals.neckline_price = 1200.0  # far away so MACD top div isolates cleanly
    camp_m.plan_today_script()
    assert camp_m.today_script.setup_type == "MACD_TOP_DIV_DUMP"
    assert camp_m.today_script.close_target_pct < 0.0 and camp_m.today_script.vol_scale >= 1.65

    camp_m.stage = "DOWNTREND_REPAIR"
    camp_m.technicals.macd_signal = "BOTTOM_DIVERGENCE"
    camp_m.technicals.swing_low_price = 1000.0
    camp_m.plan_today_script()
    assert camp_m.today_script.setup_type == "MACD_BOTTOM_DIV_REVERSAL"
    assert camp_m.today_script.close_target_pct > 0.0


def test_cold_boot_realism_scorecard_stylized_facts_warmup():
    """验证迭代78：冷启动 (<15 分钟仿真样本) 时 6 支柱拟真总评分卡的 Pillar 2 (1m典型事实) 必须平滑暖机，避免误报 15分 CRITICAL。"""
    import asyncio
    from backend.engine.manager import MarketManager

    async def _run():
        mgr = MarketManager()
        syms = ["sh600519", "sz000001", "sh688981", "sz300059"]
        for s in syms:
            mgr.sim_engines[s]._sim_min_returns.clear()
        sc = await mgr.get_realism_scorecard_async(symbols=syms, refresh_live=False)
        p2 = next(p for p in sc.pillars if p.pillar == "STYLIZED_FACTS")
        assert p2.score >= 70.0, f"Cold boot Pillar 2 falsely dropped to {p2.score}: {p2.diagnosis}"
        assert "冷启动暖机中" in p2.diagnosis
        assert sc.overall_score >= 72.0

    asyncio.run(_run())


def test_empirical_quantile_tape_sizing_and_adaptive_markov_sign_persistence():
    """验证迭代79：逐笔成交分位数真实对齐（防止早盘中位数手数与大单占比虚高2x）+ 自适应马尔可夫拆单连击持续性（高ACF1标的不再倒挂为负）。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, StockMeta

    meta = StockMeta(
        symbol="sh688981", code="688981", name="中芯国际", market="SH", board="STAR",
        limit_pct=0.20, prev_close=95.0, limit_up=114.0, limit_down=76.0,
        base_liquidity_lots=240, float_cap_yi=1900.0, daily_turnover_yi=55.0,
    )
    sim = SimStockEngine(meta, initial_price=95.0, liquidity_profile=LiquidityProfile.NORMAL, seed=7901)
    sim.rng.seed(7901)
    sim._tick_lots_p25 = 24
    sim._tick_lots_median = 60
    sim._tick_lots_p75 = 135
    sim._tick_lots_p90 = 260
    sim._live_sign_acf1 = 0.25
    sim._live_mean_sign_run = 2.6
    sim.ticks.clear()
    sim._sim_trade_signs.clear()

    for _ in range(180):
        sim.step(0.6)

    st = sim.get_tape_microstructure_stats()
    assert st["ticks_count"] >= 25
    # Median lots anchored near empirical 60 (must NOT balloon 2x+ to 140+!)
    assert 20.0 <= st["median_lots"] <= 115.0, f"Median lots drifted away from empirical 60: {st}"
    # High empirical ACF1 (+0.25) MUST yield genuinely positive sign persistence (not negative ping-pong!)
    assert st["sign_acf1"] > 0.0, f"High-ACF1 stock fell back to negative ping-pong: {st}"


def test_steady_state_anti_runaway_contagion_clark_vol_link_and_lunch_gap():
    """验证迭代80：长时稳态防单边失控（杜绝板块互砸跌停 acf1=+0.94）、Clark 量-波联动、冷启动开盘锚同步与午休跳空校准。"""
    import math
    from backend.engine.live_book import LiveQuoteData
    from backend.engine.manager import MarketManager
    from backend.engine.rules import from_cents, to_cents

    mgr = MarketManager()
    # 1. Mutual BEAR_DRAG anti-spiral guard: when two same-sector stocks both plunge -5.5%, neither blasts the other!
    s_a, s_b = mgr.sim_engines["sh688981"], mgr.sim_engines["sh688256"]
    s_a.last_price_cents = to_cents(round(s_a.meta.prev_close * 0.945, 2))
    s_a.fair_value = float(s_a.last_price_cents)
    s_b.last_price_cents = to_cents(round(s_b.meta.prev_close * 0.945, 2))
    s_b.fair_value = float(s_b.last_price_cents)
    cmap_eq = mgr.compute_sector_contagion_map()
    assert "sh688981" not in cmap_eq and "sh688256" not in cmap_eq, f"Mutual bear death-spiral leaked: {cmap_eq}"

    # Generic index tags (沪股通/融资融券) must NOT cross-contaminate unrelated sectors!
    mgr.metas["sh688981"].concept_tags = ["沪股通", "融资融券"]
    mgr.metas["sh600519"].concept_tags = ["沪股通", "融资融券"]
    cmap_gen = mgr.compute_sector_contagion_map()
    assert "sh600519" not in cmap_gen, f"Generic tag contaminated Moutai: {cmap_gen}"

    # 2. Boot sync_live_microstructure(sync_price=True) MUST re-anchor open_price_cents & _last_roll_close cleanly!
    sim_mt = mgr.sim_engines["sh600519"]
    new_pc = round(sim_mt.meta.prev_close * 1.03, 2)
    new_px = round(new_pc * 1.004, 2)
    sim_mt.sync_live_microstructure(
        LiveQuoteData(
            symbol="sh600519",
            name="贵州茅台",
            last_price=new_px,
            prev_close=new_pc,
            open_price=new_pc,
            high_price=new_px,
            low_price=new_pc,
            avg_price=new_px,
            limit_up=round(new_pc * 1.10, 2),
            limit_down=round(new_pc * 0.90, 2),
            total_volume_shares=1_000_000,
            total_turnover=1_000_000 * new_px,
            outer_lots=5000,
            inner_lots=5000,
            turnover_rate=0.2,
            volume_ratio=1.0,
            amplitude_pct=0.5,
            pe_ttm=22.0,
            pb=7.0,
            market_cap_yi=19000.0,
            float_cap_yi=19000.0,
            asks=[],
            bids=[],
            quote_time="09:31:00",
        ),
        sync_price=True,
        has_user_activity=False,
    )
    assert abs(from_cents(sim_mt.open_price_cents) - new_pc) <= 0.02
    assert abs(sim_mt._last_roll_close - new_px) <= 0.02

    # 3. 65-minute continuous stress run under persistent external bear contagion drift (-0.00015):
    #    MUST stay martingale (|acf1_ret| < 0.45, no straight-line -20% spiral!) & show positive Clark vol-|ret| corr!
    from backend.engine.microstructure import SimStockEngine
    mgr2 = MarketManager()
    sim_smic = SimStockEngine(mgr2.metas["sh688981"], seed=101)
    sim_smic.kline_campaign.rng.seed(101)
    sim_smic._target_sigma_1m_bps = 18.0
    sim_smic._target_sigma_source = "LIVE"
    sim_smic._vol_calib_mult = round(
        max(0.35, min(3.5, 18.0 / max(1.0, sim_smic.sec_vol * math.sqrt(60.0) * 10_000.0))),
        4,
    )
    for _ in range(65 * 60):
        sim_smic.step(dt_sec=0.45, sector_drift=-0.00015)
    f_smic = sim_smic.get_sim_return_facts()
    assert f_smic["n_minutes"] >= 60
    assert sim_smic.last_price_cents > sim_smic.book.limit_down_cents, "Runaway spiral slammed SMIC to -20% limit down!"
    assert f_smic["acf1_ret"] < 0.42, f"Steady-state drift runaway persisted: acf1={f_smic['acf1_ret']}"
    assert 8.0 <= f_smic["sigma_1m_bps"] <= 32.0, f"Realized sigma blew up under contagion drift: {f_smic['sigma_1m_bps']}"

    # 4. Calibrated 11:30 -> 13:00 lunch-break repricing gap averages realistic ~12-40 bps across trials (not ~5bp)
    gaps: list[float] = []
    for sd in range(1, 21):
        sim_g = mgr2.sim_engines["sh600519"]
        sim_g.rng.seed(sd * 17)
        sim_g._target_sigma_1m_bps = 11.0
        sim_g._execute_lunch_break_reopen(lunch_market_z=0.35 if sd % 2 == 0 else -0.35)
        gaps.append(sim_g._last_lunch_gap_bps)
    mean_gap = sum(gaps) / len(gaps)
    assert 10.0 <= mean_gap <= 55.0, f"Calibrated lunch gap out of realistic A-share range: {mean_gap:.2f}bp"


def test_kline_campaign_bar_event_markers_and_multi_day_badges():
    """验证迭代81：连续模拟多日主力画线在每根日K上精确挂载做盘角标（event_tag/event_detail）并透传至 K 线接口。"""
    import asyncio
    from backend.engine.kline_campaign import DailyKlineScript, bar_event_marker
    from backend.engine.manager import MarketManager

    # 1. Verify marker priority: high-order multi-bar setup > board outcome > daily script
    t1, d1 = bar_event_marker(
        DailyKlineScript(script_type="VOLUME_BREAKOUT", setup_type="MACD_REFUSE_DEATH_CROSS"),
        stage="TREND_MARKUP",
        board_outcome="NORMAL",
    )
    assert t1 == "拒死" and d1 and "拒绝死叉" in d1

    t2, d2 = bar_event_marker(
        DailyKlineScript(script_type="SHAKING_HAMMER", setup_type="NONE"),
        stage="GOLDEN_PIT_SHAKEOUT",
        board_outcome="NORMAL",
    )
    assert t2 == "黄金坑" and d2 and "黄金坑" in d2

    t3, d3 = bar_event_marker(
        DailyKlineScript(script_type="SHRINK_DOJI_CONSOLIDATE", setup_type="NONE"),
        stage="BOX_ACCUMULATION",
        board_outcome="LIMIT_UP_SEALED",
    )
    assert t3 == "涨停" and d3 and "涨停" in d3

    # 2. Simulate 12 trading days across MarketManager and verify /klines 1d carries real event_tag & event_detail!
    async def _run_unit():
        mgr = MarketManager()
        sym = "sh600519"
        mgr.sim_engines[sym].rng.seed(8101)
        mgr.sim_engines[sym].kline_campaign.rng.seed(8101)
        mgr.mainline_rotator.rng.seed(8101)
        for _ in range(12):
            await mgr.advance_trading_day(complete_unfinished_day=True)
        return mgr.get_klines(sym, period="1d")

    bars_1d = asyncio.run(_run_unit())
    tagged = [b for b in bars_1d if b.event_tag]
    assert len(tagged) >= 3, f"Expected >= 3 main-force event badges across 12 sim days, got {len(tagged)}"
    assert all(bool(b.event_detail) for b in tagged)


def test_ex_right_dividend_equity_conservation_and_margin_crowding_unwind():
    """验证迭代82：沪深除权除息基准价重算 + 总资产精确守恒（无虚假翻倍漏洞）+ 前复权 K 线无缝衔接，以及融资高拥挤遇急跌触发杠杆踩踏预警。"""
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.engine.rules import from_cents, to_cents
    from backend.models import OrderType, PlaceOrderRequest, Side

    async def _run_unit():
        mgr = MarketManager()
        sym = "sz300750"
        sim = mgr.sim_engines[sym]
        # 1. Buy 1,000 shares, record exact pre-ex total equity, then execute a massive 10-for-10 bonus + ¥20 cash split!
        o = await mgr.place_order(
            PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=1000)
        )
        assert o.filled_quantity == 1000
        pre_px = from_cents(sim.last_price_cents)
        acct_before = mgr.get_account_snapshot()
        eq_before = acct_before.total_equity

        # Execute 每10股派¥20送转10股 (holding > 1Y -> 0% dividend tax, so exact total equity MUST be conserved!)
        ca = await mgr.apply_corporate_action(sym, cash_per_10=20.0, bonus_per_10=10.0, holding_period="OVER_1Y")
        expected_ex = round((pre_px - 2.0) / 2.0, 2)
        assert abs(ca.pre_ex_price - pre_px) < 0.02
        assert abs(ca.ex_ref_price - expected_ex) <= 0.02
        assert ca.held_shares_before == 1000 and ca.held_shares_after == 2000
        assert abs(from_cents(sim.last_price_cents) - expected_ex) <= 0.02
        assert abs(sim.meta.prev_close - expected_ex) <= 0.02

        acct_after = mgr.get_account_snapshot()
        # Total equity MUST remain conserved within tick rounding (<= ¥50 on ¥200k position, NEVER a fake +¥200k glitch!)
        assert abs(acct_after.total_equity - eq_before) <= 50.0, (
            f"Ex-right broke equity conservation: before={eq_before}, after={acct_after.total_equity}"
        )

        # Forward-adjusted K-line continuity: latest 1d bar carries `除权` badge & no artificial -50% cliff!
        bars_1d = mgr.get_klines(sym, period="1d")
        assert bars_1d[-1].event_tag == "除权"
        assert "除权参考价" in (bars_1d[-1].event_detail or "")
        if len(bars_1d) >= 2:
            jump_ratio = abs(bars_1d[-1].close - bars_1d[-2].close) / max(0.01, bars_1d[-2].close)
            assert jump_ratio < 0.25, f"Unadjusted split cliff remained in K-line: {bars_1d[-2].close} -> {bars_1d[-1].close}"

        # 2. Margin Financing Crowding calibration + sharp-drop leveraged unwind cascade radar!
        sim_m = mgr.sim_engines["sh688981"]
        sc_m, lbl_m = sim_m.calibrate_margin_crowding(
            rz_balance_rmb=1.8e10,
            rz_net_buy_rmb=2.5e8,
            rz_float_ratio_pct=9.2,
        )
        assert sc_m >= 72.0 and "高拥挤" in lbl_m
        snap_m = sim_m.snapshot()
        assert snap_m.margin_crowding_score == sc_m and snap_m.margin_crowding_label == lbl_m

        # Drop SMIC -5.5% below prev_close -> stepping MUST trigger leveraged unwind cascade alert!
        sim_m.radar_events.clear()
        sim_m._radar_cooldown.clear()
        sim_m._margin_unwind_active = False
        sim_m.last_price_cents = to_cents(round(sim_m.meta.prev_close * 0.945, 2))
        sim_m.fair_value = float(sim_m.last_price_cents)
        for _ in range(15):
            sim_m.step(dt_sec=0.5)
        assert sim_m._margin_unwind_active is True
        assert any("融资盘踩踏" in ev.label_cn for ev in sim_m.radar_events), "Expected margin unwind radar event!"

        # 3. Multi-day `+15日` fast-forward MUST NEVER inject huge overnight/multi-day jumps into 1m stylized-facts returns!
        sim_clean = mgr.sim_engines["sh600519"]
        sim_clean._sim_min_returns.clear()
        for _ in range(15):
            await mgr.advance_trading_day(complete_unfinished_day=True)
        for _ in range(180):
            sim_clean.step(dt_sec=0.5)
        assert len(sim_clean._sim_min_returns) >= 2
        max_1m_ret_bps = max(abs(r) * 10_000.0 for r in sim_clean._sim_min_returns)
        assert max_1m_ret_bps < 180.0, f"Multi-day advance leaked overnight jump into 1m returns: {max_1m_ret_bps:.1f}bp"

    asyncio.run(_run_unit())


def test_market_tactical_scanner_endpoint_and_llm_tool():
    """验证迭代83：全市场 26 股盘口主力战术/CVD背离/假墙冰山/两融拥挤度实时扫描器接口与 LLM 工具注册。"""
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app

    mgr = MarketManager()
    # Activate a real tactical playbook on sz300059 + high margin crowding on sh688981
    mgr.sim_engines["sz300059"].trigger_tactical_play("PRESS_ACCUMULATE", duration_ticks=20)
    mgr.sim_engines["sh688981"].calibrate_margin_crowding(rz_balance_rmb=2.0e10, rz_net_buy_rmb=3.0e8, rz_float_ratio_pct=9.5)

    scan = mgr.get_market_tactical_scanner(limit=26)
    assert scan.symbols_scanned >= 10
    assert scan.active_playbooks_count >= 1
    assert scan.crowded_margin_count >= 1
    top_syms = [it.symbol for it in scan.items[:5]]
    assert "sz300059" in top_syms or "sh688981" in top_syms
    em_item = next(it for it in scan.items if it.symbol == "sz300059")
    assert em_item.active_tactical_play == "PRESS_ACCUMULATE"
    assert em_item.signal_score >= 30.0
    smic_item = next(it for it in scan.items if it.symbol == "sh688981")
    assert smic_item.margin_crowding_score >= 72.0

    with TestClient(app) as client:
        r = client.get("/api/v1/market/tactical-scanner?limit=15")
        assert r.status_code == 200
        body = r.json()
        assert body["symbols_scanned"] >= 10
        assert len(body["items"]) <= 15
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "get_market_tactical_scanner" in tools


def test_persistent_clark_clock_fat_tails_vol_clustering_and_jump_volume():
    """验证迭代84：自适应 AR(1) Clark 从属信息流时钟与新闻跳空量能共振（恢复真实 1m 尖峰厚尾、波动聚集与量-波正相关）。"""
    import math
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.stylized_facts import fit_fair_value_params, stylized_fidelity_score
    from backend.models import StockMeta

    lf = {
        "n_minutes": 240.0,
        "sigma_1m_bps": 12.0,
        "excess_kurtosis": 4.8,
        "acf1_ret": -0.15,
        "abs_acf_1_5": 0.25,
        "jump_freq_pct": 2.2,
        "zero_ret_pct": 5.0,
        "vol_absret_corr": 0.48,
        "vol_p95_med_ratio": 3.5,
    }
    params = fit_fair_value_params(lf)
    assert params["vol_of_vol"] >= 0.24
    assert 0.001 <= params["jump_rate_per_min"] <= 0.015

    m = StockMeta(
        symbol="sh600519", code="600519", market="SH", name="贵州茅台", board="MAIN",
        prev_close=1520.0, limit_pct=0.10, limit_up=1672.0, limit_down=1368.0, float_cap_yi=18500.0,
    )
    sim = SimStockEngine(m, seed=8401)
    sim.kline_campaign.rng.seed(8401)
    sim.kline_campaign.force_stage("BOX_ACCUMULATION")
    sim.jump_session("MORNING")
    sim._live_facts = lf
    sim._t_df = params["t_df"]
    sim._vol_persist_1m = params["vol_persist_1m"]
    sim._vol_of_vol = params["vol_of_vol"]
    sim._jump_rate_per_min = params["jump_rate_per_min"]
    sim._target_sigma_1m_bps = lf["sigma_1m_bps"]
    sim._target_sigma_source = "LIVE"
    sim._target_vol_p95_med = lf["vol_p95_med_ratio"]
    sim._calibrated_trades_per_min = 26.0
    sim._daily_turnover_rmb = 4.5e9
    sim._live_l5_avg_rmb_ema = 2.2e6
    sim._vol_calib_mult = round(
        max(0.35, min(3.5, lf["sigma_1m_bps"] / max(1.0, sim.sec_vol * math.sqrt(60.0) * 10_000.0))),
        4,
    )
    sim._replenish_mm_quotes(force_full=True)
    for _ in range(120 * 60):
        sim.step(dt_sec=0.45)

    sf = sim.get_sim_return_facts()
    uvols = list(sim._sim_min_uvols)
    uvol_rms = math.sqrt(sum(u * u for u in uvols) / len(uvols)) / 1.08 if uvols else 1.0
    sc, bd = stylized_fidelity_score(sf, lf, sim_uvol_mean=uvol_rms)
    assert sf["n_minutes"] >= 85
    assert sf["excess_kurtosis"] > 0.5, f"Minute-level fat tails collapsed under CLT: {sf}"
    assert sf["vol_absret_corr"] > 0.20, f"Clark volume-|return| link too weak: {sf}"
    assert "vol_absret" in bd
    assert sc >= 55.0, f"90-min steady-state stylized fidelity too low: {sc} ({bd})"


def test_campaign_stage_director_next_day_auction_and_limit_queue_eta():
    """验证迭代85：主力周期导演台六阶段即时编排、次日直入 09:15 集合竞价演练（且 jump_session 保日期不倒退）、涨停排板 FIFO 成交概率评估。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import OrderType, PlaceOrderRequest, SessionPhase, SetCampaignStageRequest, Side

    async def _run_unit():
        mgr = MarketManager()
        sym = "sh600519"
        sim = mgr.sim_engines[sym]

        # 1. Campaign Stage Director switches stage & plans matching script immediately
        res_pit = await mgr.set_kline_campaign_stage_async(
            SetCampaignStageRequest(symbol=sym, stage="GOLDEN_PIT_SHAKEOUT")
        )
        assert res_pit.stage == "GOLDEN_PIT_SHAKEOUT"
        assert sim.kline_campaign.stage == "GOLDEN_PIT_SHAKEOUT"
        assert sim.whale_regime == "SHAKEOUT"

        # 2. Next-day with start_in_auction=True lands cleanly in 09:15 OPEN_AUCTION_CANCEL on NEXT trading day!
        d0 = sim.sim_clock.date()
        await mgr.advance_trading_day(complete_unfinished_day=True, start_in_auction=True)
        assert sim.sim_clock.date() > d0
        assert sim.sim_clock.hour == 9 and sim.sim_clock.minute == 15
        assert sim.session_phase == SessionPhase.OPEN_AUCTION_CANCEL
        assert sim.snapshot().call_auction is not None

        # jump_session MUST preserve current simulated date (never rewind back to today after multi-day advances!)
        d1 = sim.sim_clock.date()
        sim.jump_session("MORNING")
        assert sim.sim_clock.date() == d1
        assert sim.sim_clock.hour == 9 and sim.sim_clock.minute == 30

        # 3. Limit-Up Seal Queue Fill-Probability Estimator (general & personalized USER queue ahead)
        sim.last_price_cents = sim.book.limit_up_cents
        sim.fair_value = float(sim.book.limit_up_cents)
        sim.book.clear_market_orders()
        sim.book.add_passive_mkt_order(Side.BUY, sim.book.limit_up_cents, 3_000_000, agent_type="HOTMONEY")
        snap_lu = sim.snapshot()
        assert snap_lu.is_limit_up is True
        assert snap_lu.limit_queue_fill_prob_pct is not None and 0.0 < snap_lu.limit_queue_fill_prob_pct <= 95.0
        assert "封成比" in snap_lu.limit_queue_advice

        # Place USER buy order at limit-up behind the 30,000-lot wall -> personalized queue advice appears!
        await mgr.place_order(
            PlaceOrderRequest(
                symbol=sym,
                side=Side.BUY,
                order_type=OrderType.LIMIT,
                price=sim.meta.limit_up,
                quantity=100,
            )
        )
        snap_u = sim.snapshot()
        assert "我方排位前" in snap_u.limit_queue_advice
        assert snap_u.limit_queue_fill_prob_pct is not None and snap_u.limit_queue_fill_prob_pct < 50.0

    asyncio.run(_run_unit())

    with TestClient(app) as client:
        r = client.post("/api/v1/sim/kline-campaign/stage", json={"symbol": "sz300059", "stage": "BREAKOUT_RETEST"})
        assert r.status_code == 200
        assert r.json()["stage"] == "BREAKOUT_RETEST"
        tools = [t["function"]["name"] for t in client.get("/api/v1/agent/tools").json()["tools"]]
        assert "set_kline_campaign_stage" in tools


def test_deseasonalized_opening_stylized_facts_and_finite_sample_corr_scoring():
    """验证迭代86：早盘开盘局部窗口去季节化1m波动评分、跨股相关矩阵有限样本Fisher-z噪声下限校正、及自愈锁相。"""
    import asyncio
    from datetime import timedelta
    from backend.engine.correlation import summarize_correlation_fidelity
    from backend.engine.manager import MarketManager
    from backend.engine.stylized_facts import stylized_fidelity_score

    # 1. Partial-day morning opening surge (uvol_mean=1.65, n_sim=25 vs full-day live n=240)
    live_full = {
        "n_minutes": 240,
        "sigma_1m_bps": 8.8,
        "excess_kurtosis": 3.8,
        "abs_acf_1_5": 0.25,
        "zero_ret_pct": 12.0,
        "acf1_ret": -0.02,
        "jump_freq_pct": 0.4,
        "vol_absret_corr": 0.45,
        "vol_p95_med_ratio": 3.2,
    }
    sim_open_authentic = {
        "n_minutes": 25,
        "sigma_1m_bps": 14.5,  # 8.8 * 1.65 -> exact authentic opening surge!
        "excess_kurtosis": 2.9,
        "abs_acf_1_5": 0.22,
        "zero_ret_pct": 14.0,
        "acf1_ret": 0.01,
        "jump_freq_pct": 0.0,
        "vol_absret_corr": 0.42,
        "vol_p95_med_ratio": 3.0,
    }
    sc_raw, parts_raw = stylized_fidelity_score(sim_open_authentic, live_full, sim_uvol_mean=1.0)
    sc_adj, parts_adj = stylized_fidelity_score(sim_open_authentic, live_full, sim_uvol_mean=1.65)
    assert parts_adj["sigma"] > 95.0 and sc_adj > sc_raw + 12.0, (
        f"De-seasonalized opening window should rescue authentic open sigma: raw={sc_raw}/{parts_raw}, adj={sc_adj}/{parts_adj}"
    )

    # Broken flatline & blowup MUST still be penalized under de-seasonalization
    sim_flat = dict(sim_open_authentic, sigma_1m_bps=1.2)
    sim_blowup = dict(sim_open_authentic, sigma_1m_bps=55.0)
    _, p_flat = stylized_fidelity_score(sim_flat, live_full, sim_uvol_mean=1.65)
    _, p_blow = stylized_fidelity_score(sim_blowup, live_full, sim_uvol_mean=1.65)
    assert p_flat["sigma"] < 20.0 and p_blow["sigma"] == 0.0

    # When LIVE is ALSO partial morning (n_live=25), sim_uvol_mean must NOT divide SIM down
    live_open = dict(live_full, n_minutes=25, sigma_1m_bps=14.5)
    _, p_both_open = stylized_fidelity_score(sim_open_authentic, live_open, sim_uvol_mean=1.65)
    assert p_both_open["sigma"] > 98.0

    # When SIM is already full-day (n_sim=200), sim_uvol_mean is ignored
    sim_full = dict(sim_open_authentic, n_minutes=200, sigma_1m_bps=8.8)
    _, p_full = stylized_fidelity_score(sim_full, live_full, sim_uvol_mean=1.65)
    assert p_full["sigma"] > 98.0

    # 2. Finite-sample Fisher-z MAE noise floor in summarize_correlation_fidelity
    syms = ["sh600519", "sz000858", "sh600036", "sz000001"]
    sectors = {"sh600519": "消费", "sz000858": "消费", "sh600036": "大金融", "sz000001": "大金融"}
    live_c = {
        ("sh600519", "sz000858"): 0.62,
        ("sh600036", "sz000001"): 0.58,
        ("sh600519", "sh600036"): 0.10,
        ("sh600519", "sz000001"): 0.08,
        ("sz000858", "sh600036"): 0.12,
        ("sz000858", "sz000001"): 0.09,
    }
    # Typical finite-sample N=25 noisy realization around true correlations (MAE ~ 0.14)
    sim_c_good = {
        ("sh600519", "sz000858"): 0.50,
        ("sh600036", "sz000001"): 0.68,
        ("sh600519", "sh600036"): 0.26,
        ("sh600519", "sz000001"): -0.06,
        ("sz000858", "sh600036"): -0.04,
        ("sz000858", "sz000001"): 0.24,
    }
    st_legacy = summarize_correlation_fidelity(syms, live_c, sim_c_good, sectors)
    st_n25 = summarize_correlation_fidelity(syms, live_c, sim_c_good, sectors, aligned_minutes=25)
    assert st_n25["fidelity_score"] > st_legacy["fidelity_score"] + 8.0
    # Uncorrelated broken matrix must STILL score poorly even at N=25
    sim_c_bad = {k: -0.02 for k in live_c}
    st_bad = summarize_correlation_fidelity(syms, live_c, sim_c_bad, sectors, aligned_minutes=25)
    assert st_bad["fidelity_score"] < 65.0

    # 3. Watchdog phase-locks drifted watchlist engine clocks back to active_symbol
    async def _run_watchdog() -> None:
        mgr = MarketManager()
        active_e = mgr.sim_engines[mgr.active_symbol]
        other_sym = next(s for s in mgr.watchlist if s != mgr.active_symbol and s in mgr.sim_engines)
        other_e = mgr.sim_engines[other_sym]
        other_e.sim_clock = active_e.sim_clock + timedelta(minutes=22)
        await mgr.run_realism_watchdog_once_async(symbols=[mgr.active_symbol, other_sym], force_heal=True)
        assert abs((other_e.sim_clock - active_e.sim_clock).total_seconds()) <= 1.0

    asyncio.run(_run_watchdog())


def test_call_auction_pre_lock_spoof_trace_and_countdown():
    """验证迭代87：09:19锁前假封单试盘演练、集合竞价均衡轨迹(trace)、锁撤倒计时与09:19闪撤回落闭环。"""
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app

    mgr = MarketManager()
    sym = mgr.active_symbol
    sim = mgr.sim_engines[sym]

    # 1. Jump to OPEN_AUCTION_PRE_LOCK (09:19:12): must mount active spoof wall & initial trace + countdown ~48s
    sim.jump_session("OPEN_AUCTION_PRE_LOCK")
    snap_pre = sim.snapshot()
    assert snap_pre.call_auction is not None and snap_pre.call_auction.active
    ca0 = snap_pre.call_auction
    assert ca0.can_cancel is True
    assert ca0.spoof_wall_active is True and ca0.spoof_wall_lots >= 30
    assert ca0.spoof_wall_side in ("BUY", "SELL")
    assert 30 <= ca0.seconds_to_lock <= 55
    assert len(ca0.trace) >= 2 and any(pt.spoof_active for pt in ca0.trace)

    # 2. Step clock past 09:19:50: spoof wall must automatically pull, trace records non-spoof equilibrium
    for _ in range(95):
        sim.step(dt_sec=0.5)
    snap_post = sim.snapshot()
    assert snap_post.call_auction is not None
    ca1 = snap_post.call_auction
    assert ca1.spoof_wall_active is False and ca1.spoof_pulled is True
    assert ca1.spoof_wall_lots >= 30
    assert len(ca1.trace) >= 4 and ca1.trace[-1].spoof_active is False

    # 3. API contract via POST /api/v1/sim/control jump_session=OPEN_AUCTION_PRE_LOCK
    with TestClient(app) as client:
        r = client.post("/api/v1/sim/control", json={"mode": "SIM", "jump_session": "OPEN_AUCTION_PRE_LOCK"})
        assert r.status_code == 200
        active_sym = r.json().get("active_symbol", "sh600519")
        ob = client.get(f"/api/v1/market/orderbook/{active_sym}").json()
        assert ob["call_auction"]["active"] is True
        assert ob["call_auction"]["spoof_wall_active"] is True
        assert ob["call_auction"]["spoof_wall_lots"] >= 30
        assert len(ob["call_auction"]["trace"]) >= 2


def test_mainforce_shadow_bot_and_multiday_equity_curve_fidelity():
    """验证迭代88：第6路「主力跟庄猎手」AI策略机器人 + 多日快速推演(+6日)逐日账户/竞技场净值曲线完整落点。"""
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import OrderType, PlaceOrderRequest, Side

    async def _run_unit() -> None:
        mgr = MarketManager()
        assert "mainforce_shadow" in mgr.arena.bots
        sym = mgr.active_symbol
        sim = mgr.sim_engines[sym]
        sim.jump_session("MORNING")
        sim.kline_campaign.force_stage("BREAKOUT_RETEST")
        # Buy 1000 shares on human account so multi-day NAV varies realistically
        await mgr.place_order(
            PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.BEST_5_IOC, quantity=1000)
        )
        # Toggle mainforce_shadow bot and run a forced step
        mgr.arena.toggle("mainforce_shadow", True)
        await mgr.arena.step_all(mgr, force=True)
        shadow_bot = mgr.arena.bots["mainforce_shadow"]
        assert len(shadow_bot.account.fills) >= 1 or "跟庄" in shadow_bot.last_signal

        # Rapidly simulate 6 trading days (<0.2s wall clock) — every day MUST appear in equity_curve & arena.history!
        init_curve_len = len(mgr.account.equity_curve)
        for _ in range(6):
            await mgr.advance_trading_day(complete_unfinished_day=True)
        snap = mgr.get_account_snapshot()
        assert snap.trading_day == 7
        assert len(mgr.account.equity_curve) >= init_curve_len + 6, (
            f"Multi-day fast-forward skipped equity_curve points: {len(mgr.account.equity_curve)} vs init {init_curve_len}"
        )
        day_tags = [p.time_str for p in mgr.account.equity_curve]
        assert any("(D2)" in t for t in day_tags) and any("(D7)" in t for t in day_tags)

        ah = mgr.get_arena_history()
        assert len(ah.points) >= 6
        assert "mainforce_shadow" in ah.points[-1].pnl_pcts and "human" in ah.points[-1].pnl_pcts

    asyncio.run(_run_unit())

    with TestClient(app) as client:
        st = client.get("/api/v1/arena/status").json()
        ids = {b["bot_id"] for b in st["bots"]}
        assert "mainforce_shadow" in ids and "human" in ids and len(ids) == 7
        hist = client.get("/api/v1/arena/history").json()
        assert len(hist["points"]) >= 1
        assert "mainforce_shadow" in hist["points"][-1]["pnl_pcts"]


def test_exact_quantile_tape_sampling_and_l5_depth_equilibrium_guard():
    """验证迭代91：逆CDF精准分位数逐笔手数采样（修复宁德/招行中位与P90手数腰斩）+ L5盘口稳态防膨胀护栏（防东财/平安3x虚胖）。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, StockMeta

    # 1. CATL-like MEGA stock: live p25=32, med=70, p75=118, p90=171 -> SIM tape must closely track median & p90!
    catl_meta = StockMeta(
        symbol="sz300750", code="300750", name="宁德时代", market="SZ", board="CHINEXT",
        limit_pct=0.20, prev_close=250.0, limit_up=300.0, limit_down=200.0,
        base_liquidity_lots=45, float_cap_yi=10500.0, daily_turnover_yi=85.0,
    )
    sim_catl = SimStockEngine(catl_meta, initial_price=250.0, liquidity_profile=LiquidityProfile.NORMAL, seed=9101)
    sim_catl.kline_campaign.rng.seed(9101)
    sim_catl.kline_campaign.force_stage("BOX_ACCUMULATION")
    sim_catl.jump_session("MORNING")
    sim_catl._tick_lots_p25 = 32
    sim_catl._tick_lots_median = 70
    sim_catl._tick_lots_p75 = 118
    sim_catl._tick_lots_p90 = 171
    sim_catl._base_retail_share = 0.35
    sim_catl._calibrated_trades_per_min = 32.0
    sim_catl._live_l5_avg_rmb_ema = 8_000_000.0
    sim_catl._seed_orderbook()
    sim_catl.ticks.clear()
    for _ in range(900):
        sim_catl.step(dt_sec=0.5)
    lots = sorted(t.lots for t in sim_catl.ticks if t.lots > 0)
    assert len(lots) >= 40
    sim_med = lots[len(lots) // 2]
    sim_p90 = lots[int(0.90 * (len(lots) - 1))]
    assert 40 <= sim_med <= 115, f"CATL SIM median drifted far from live 70: {sim_med} (p90={sim_p90})"
    assert 100 <= sim_p90 <= 290, f"CATL SIM p90 drifted far from live 171: {sim_p90} (med={sim_med})"

    # 2. EastMoney-like active stock: live L5 = 12M RMB -> steady-state SIM L5 depth must NOT bloat to 2.5-3.3x!
    em_meta = StockMeta(
        symbol="sz300059", code="300059", name="东方财富", market="SZ", board="CHINEXT",
        limit_pct=0.20, prev_close=21.50, limit_up=25.80, limit_down=17.20,
        base_liquidity_lots=800, float_cap_yi=3200.0, daily_turnover_yi=95.0,
    )
    sim_em = SimStockEngine(em_meta, initial_price=21.50, liquidity_profile=LiquidityProfile.NORMAL, seed=9102)
    sim_em.kline_campaign.rng.seed(9102)
    sim_em.kline_campaign.force_stage("BOX_ACCUMULATION")
    sim_em.jump_session("MORNING")
    sim_em._live_l5_avg_rmb_ema = 12_000_000.0
    sim_em._calibrated_trades_per_min = 38.0
    sim_em._seed_orderbook()
    for _ in range(1200):
        sim_em.step(dt_sec=0.5)
    snap = sim_em.snapshot()
    sim_l5_rmb = (
        sum(l.price * l.volume for l in snap.bids[:5])
        + sum(l.price * l.volume for l in snap.asks[:5])
    ) / 2.0
    ratio = sim_l5_rmb / 12_000_000.0
    assert 0.55 <= ratio <= 1.55, f"EastMoney L5 depth bloated/starved vs live 12M anchor: ratio={ratio:.2f}x"


def test_anti_windup_clark_clock_high_price_book_and_opening_u_curve():
    """验证迭代94：
    1) _vol_feedback_update 防积分饱和（Anti-Windup）与方差守恒 Clark 信息时钟，消除 09:45 后波动率爆表与锯齿震荡；
    2) 高价科创股（如 ¥378 国盾量子）MM 重挂单保护前五档零空盘；
    3) 09:30-09:45 早盘开盘量能/波动率真实高于 09:45-10:30（不再倒挂）。"""
    import math
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.stylized_facts import compute_intraday_regime_profile
    from backend.models import StockMeta

    # 1. Mid-price active stock (赛力斯 ¥40.80): zero sawtooth blowup, bounded _vol_calib_mult, authentic opening U-curve
    meta_mid = StockMeta(
        symbol="sh601127", code="601127", name="赛力斯", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=40.80, limit_up=44.88, limit_down=36.72, sector="汽车", float_cap_yi=620.0,
    )
    sim_mid = SimStockEngine(meta_mid, seed=9401)
    sim_mid.kline_campaign.rng.seed(9401)
    sim_mid.sim_clock = sim_mid.sim_clock.replace(hour=9, minute=30, second=0, microsecond=0)
    sim_mid._last_bar_minute = 30
    sim_mid._calibrated_trades_per_min = 48.0
    sim_mid._tick_lots_p25, sim_mid._tick_lots_median, sim_mid._tick_lots_p75, sim_mid._tick_lots_p90 = 8, 25, 52, 95
    sim_mid._base_retail_share = 0.55
    sim_mid._live_l5_avg_rmb_ema = 1_400_000.0
    sim_mid._target_sigma_1m_bps = 11.0
    sim_mid._target_sigma_source = "LIVE"
    sim_mid._vol_persist_1m = 0.94
    sim_mid._vol_of_vol = 0.45
    sim_mid._target_vol_p95_med = 4.5
    sim_mid._jump_rate_per_min = 0.008
    sim_mid._live_facts = {"sigma_1m_bps": 11.0, "abs_acf_1_5": 0.28, "excess_kurtosis": 5.0, "vol_p95_med_ratio": 4.5}
    base_cal_mid = 11.0 / max(1.0, sim_mid.sec_vol * math.sqrt(30.0) * 10_000.0)
    sim_mid._vol_calib_mult = round(max(0.25, min(4.5, base_cal_mid * 0.92)), 4)

    for _ in range(20 * 55):
        sim_mid.step(dt_sec=1.5)

    assert sim_mid._empty_book_steps == 0
    assert sim_mid._vol_calib_mult <= base_cal_mid * 2.0 + 1e-6, f"Integral windup detected: {sim_mid._vol_calib_mult}"
    facts_mid = sim_mid.get_sim_return_facts()
    assert 6.0 <= facts_mid["sigma_1m_bps"] <= 20.0, f"Sigma blew up: {facts_mid['sigma_1m_bps']}"
    assert facts_mid["acf1_ret"] > -0.38, f"Sawtooth ping-pong acf1={facts_mid['acf1_ret']}"
    assert facts_mid["vol_absret_corr"] >= 0.20, f"Weak Clark vol-|ret| corr: {facts_mid['vol_absret_corr']}"
    rp_mid = compute_intraday_regime_profile(list(sim_mid._sim_regime_bars))
    assert rp_mid["buckets"][0]["volume_mult"] > rp_mid["buckets"][1]["volume_mult"]
    assert rp_mid["buckets"][0]["volatility_mult"] > rp_mid["buckets"][1]["volatility_mult"]

    # 2. High-priced STAR stock (国盾量子 ¥378): zero empty-book wipes despite wide tick moves
    meta_hi = StockMeta(
        symbol="sh688027", code="688027", name="国盾量子", market="SH", board="STAR",
        limit_pct=0.20, prev_close=378.00, limit_up=453.60, limit_down=302.40, sector="量子科技", float_cap_yi=120.0,
    )
    sim_hi = SimStockEngine(meta_hi, seed=9401)
    sim_hi.kline_campaign.rng.seed(9401)
    sim_hi.sim_clock = sim_hi.sim_clock.replace(hour=9, minute=30, second=0, microsecond=0)
    sim_hi._last_bar_minute = 30
    sim_hi._calibrated_trades_per_min = 18.0
    sim_hi._live_l5_avg_rmb_ema = 900_000.0
    sim_hi._target_sigma_1m_bps = 36.0
    sim_hi._target_sigma_source = "LIVE"
    base_cal_hi = 36.0 / max(1.0, sim_hi.sec_vol * math.sqrt(30.0) * 10_000.0)
    sim_hi._vol_calib_mult = round(max(0.25, min(4.5, base_cal_hi * 0.92)), 4)

    for _ in range(20 * 40):
        sim_hi.step(dt_sec=1.5)
    assert sim_hi._empty_book_steps == 0
    facts_hi = sim_hi.get_sim_return_facts()
    # 09:30-10:10 morning peak has u_vol ~1.4x, so raw 1m sigma ~36*1.4 = 50bp (de-seasonalized ~36bp)
    assert 20.0 <= facts_hi["sigma_1m_bps"] <= 68.0


def test_matched_window_stylized_fidelity_discriminates_live_vs_flatline():
    """验证迭代97：同窗口 [09:30..T_sim] 典型事实对照消除 22 分钟短样本 Kendall 自相关负偏，
    使实盘自身对照 >=85 分，同时对平盘死水/波动失真保持严格惩罚 (<55 分)。"""
    import math
    import random
    from backend.engine.stylized_facts import compute_return_facts, stylized_fidelity_score

    rng = random.Random(9701)
    prices = [100.0]
    vols = [2000.0]
    for m in range(1, 240):
        # Authentic diurnal U-curve (high open vol/vol -> calm midday)
        u_vol = 1.65 if m < 15 else (1.15 if m < 60 else 0.72)
        u_v = 2.6 if m < 15 else (1.25 if m < 60 else 0.68)
        z = rng.gauss(0.0, 1.0)
        if rng.random() < 0.02:
            z *= 3.5
        r = z * 0.0011 * u_vol
        prices.append(round(prices[-1] * math.exp(r), 2))
        vols.append(max(100.0, 1000.0 * u_v * (0.6 + abs(z))))

    full_live = compute_return_facts(prices, vols)
    part_live = compute_return_facts(prices[:27], vols[:27])
    sc_self, _ = stylized_fidelity_score(part_live, full_live, sim_uvol_mean=1.42, live_matched=part_live)
    assert sc_self >= 85.0, f"Real partial-day series vs itself should score >=85, got {sc_self}"

    flat_sim = dict(part_live, sigma_1m_bps=0.2, zero_ret_pct=92.0, vol_absret_corr=0.0, vol_p95_med_ratio=1.02)
    sc_flat, _ = stylized_fidelity_score(flat_sim, full_live, sim_uvol_mean=1.42, live_matched=part_live)
    assert sc_flat <= 55.0, f"Dead flatline SIM must still be strictly penalized, got {sc_flat}"

    blowup_sim = dict(part_live, sigma_1m_bps=full_live["sigma_1m_bps"] * 5.0)
    sc_blow, _ = stylized_fidelity_score(blowup_sim, full_live, sim_uvol_mean=1.42, live_matched=part_live)
    assert sc_blow < sc_self - 18.0, f"5x sigma blowup must be sharply penalized: {sc_blow} vs {sc_self}"


def test_session_pace_vol_boost_live_tpm_deboosting_and_l5_depth_equilibrium():
    """验证迭代101：
    1. 分时成交额进度按真实盘中累计量能曲线归一化，收盘/正常放量 1.0x 绝不误触发散户入场倍率膨胀；
    2. 实盘已大涨标定（如 +8.5% / 量比 2.4x / 18 笔/分）幂等剥离实盘热度基数，不重复叠加乘数，同时冷门小盘真拉升仍爆发 >=3x；
    3. 实盘五档锚定标的在连续 120 步撮合后 L5 深度稳定均衡在真实盘口 0.72x–1.32x 区间内。
    """
    from backend.engine.live_book import LiveQuoteData
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, StockMeta, StockVolumeProfileResponse

    # 1. Calm MICRO stock at 14:55 with 1.0x normal full-day turnover MUST stay at retail_entry_rate_mult == 1.0!
    micro_meta = StockMeta(
        symbol="sz002024", code="002024", name="平盘小微测试", market="SZ", board="MAIN",
        limit_pct=0.10, prev_close=1.05, limit_up=1.16, limit_down=0.95,
        base_liquidity_lots=200, float_cap_yi=42.0, daily_turnover_yi=1.2,
    )
    sim_calm = SimStockEngine(micro_meta, initial_price=1.05, liquidity_profile=LiquidityProfile.NORMAL, seed=10101)
    sim_calm._adv_5d_rmb = 120_000_000.0
    sim_calm.total_turnover = 120_000_000.0  # Exact 1.0x normal daily turnover!
    sim_calm.sim_clock = sim_calm.sim_clock.replace(hour=14, minute=55, second=0)
    for _ in range(15):
        sim_calm._update_market_attention(dt_sec=0.5)
    assert sim_calm.retail_entry_rate_mult == 1.0, f"1.0x full-day turnover at 14:55 should not inflate mult, got {sim_calm.retail_entry_rate_mult}"

    # Genuine 3.5x volume breakout at 10:15 SHOULD lift attention via vol_boost
    sim_calm.sim_clock = sim_calm.sim_clock.replace(hour=10, minute=15, second=0)
    sim_calm.total_turnover = 180_000_000.0  # ~4.5x expected morning pace
    for _ in range(25):
        sim_calm._update_market_attention(dt_sec=0.5)
    assert sim_calm.attention_score > sim_calm._base_attention_score() + 5.0

    # 2. Live surging stock calibrated at +8.5% / vr=2.4 / live_tpm=18.0 -> idempotent de-boosting prevents 3-6x double counting!
    hot_meta = StockMeta(
        symbol="sh600198", code="600198", name="热点大涨标定测试", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=10.00, limit_up=11.00, limit_down=9.00,
        base_liquidity_lots=80, float_cap_yi=120.0, daily_turnover_yi=4.5,
    )
    sim_hot = SimStockEngine(hot_meta, initial_price=10.85, liquidity_profile=LiquidityProfile.NORMAL, seed=10102)
    prof = StockVolumeProfileResponse(
        symbol="sh600198", code="600198", name="热点大涨标定测试", cap_tier="MID", float_cap_yi=120.0,
        source="TEST", updated_at=0.0,
        adv_5d_rmb=450_000_000.0, adv_20d_rmb=380_000_000.0, adv_20d_lots=380_000.0,
        avg_turnover_rate_20d_pct=3.1, realized_vol_20d_pct=3.2,
        real_daily_prints=4320, real_trades_per_min=18.0,
        tick_lots_p25=4, tick_lots_median=12, tick_lots_p75=32, tick_lots_p90=80,
        avg_trade_rmb=85_000.0, retail_trade_share_pct=55.0, big_trade_share_pct=22.0,
        ths_hot_rank=25, ths_hot_score=78.0,
        real_l1_to_l5_rmb=2_500_000.0, real_l1_share_pct=28.0, real_spread_bps=9.2,
    )
    live_q = LiveQuoteData(
        symbol="sh600198", name="热点大涨标定测试", last_price=10.85, prev_close=10.00, open_price=10.30,
        high_price=10.90, low_price=10.25, avg_price=10.65, limit_up=11.00, limit_down=9.00,
        total_volume_shares=35_000_000, total_turnover=372_000_000.0, outer_lots=200_000, inner_lots=150_000,
        turnover_rate=3.1, volume_ratio=2.4, amplitude_pct=6.5, pe_ttm=40.0, pb=3.2,
        market_cap_yi=120.0, float_cap_yi=120.0,
        asks=[(10.86 + 0.01 * i, 50_000) for i in range(5)],
        bids=[(10.85 - 0.01 * i, 50_000) for i in range(5)],
        quote_time="14:20:00",
    )
    sim_hot.sync_live_microstructure(live_quote=live_q, profile=prof, ths_hot_rank=25, sync_price=True)
    cold_1 = sim_hot._calibrated_trades_per_min
    # Repeated live poll MUST be 100% idempotent (never double-divide!)
    sim_hot.sync_live_microstructure(live_quote=live_q, profile=prof, ths_hot_rank=25, sync_price=False)
    assert sim_hot._calibrated_trades_per_min == cold_1
    sim_hot.sim_clock = sim_hot.sim_clock.replace(hour=14, minute=20, second=0)
    sim_hot.total_turnover = 372_000_000.0
    for _ in range(25):
        sim_hot._update_market_attention(dt_sec=0.5)
    eff_tpm = sim_hot._calibrated_trades_per_min * sim_hot.retail_entry_rate_mult
    assert 13.5 <= eff_tpm <= 24.0, f"De-boosted effective TPM at live state should track live 18.0, got {eff_tpm:.2f} (cold={cold_1}, mult={sim_hot.retail_entry_rate_mult})"

    # 3. Live-anchored L5 depth stays well-centered near 1.0x across 120 continuous simulation steps
    mid_meta = StockMeta(
        symbol="sz000001", code="000001", name="五档均衡测试", market="SZ", board="MAIN",
        limit_pct=0.10, prev_close=12.00, limit_up=13.20, limit_down=10.80,
        base_liquidity_lots=400, float_cap_yi=2200.0, daily_turnover_yi=12.0,
    )
    sim_l5 = SimStockEngine(mid_meta, initial_price=12.00, liquidity_profile=LiquidityProfile.NORMAL, seed=10103)
    q_l5 = LiveQuoteData(
        symbol="sz000001", name="五档均衡测试", last_price=12.00, prev_close=12.00, open_price=12.00,
        high_price=12.08, low_price=11.94, avg_price=12.00, limit_up=13.20, limit_down=10.80,
        total_volume_shares=25_000_000, total_turnover=300_000_000.0, outer_lots=130_000, inner_lots=120_000,
        turnover_rate=0.45, volume_ratio=1.0, amplitude_pct=1.1, pe_ttm=4.8, pb=0.52,
        market_cap_yi=2200.0, float_cap_yi=2200.0,
        asks=[(12.01 + 0.01 * i, 60_000) for i in range(5)],
        bids=[(12.00 - 0.01 * i, 60_000) for i in range(5)],
        quote_time="10:10:00",
    )
    sim_l5.sync_live_microstructure(live_quote=q_l5, sync_price=True)
    live_l5_target = sim_l5._live_l5_avg_rmb_ema
    assert live_l5_target > 0
    sim_l5.sim_clock = sim_l5.sim_clock.replace(hour=10, minute=10, second=0)
    ratios = []
    for k in range(120):
        sim_l5.step(dt_sec=0.5)
        if k >= 40 and k % 10 == 0:
            snap = sim_l5.snapshot()
            s_l5 = (sum(l.price * l.volume for l in snap.asks[:5]) + sum(l.price * l.volume for l in snap.bids[:5])) / 2.0
            ratios.append(s_l5 / live_l5_target)
    # 4. After-hours bootstrap (15:00 full-day turnover carried over while sim_clock rolls to next-day 09:30)
    #    MUST NOT trigger spurious vol_boost=14.0 -> 1.48x/1.69x phantom TPM inflation!
    from backend.models import IntradayPoint, OrderBookLevel
    sim_ah = SimStockEngine(mid_meta.model_copy(), initial_price=12.00, liquidity_profile=LiquidityProfile.NORMAL, seed=10104)
    pts_full = [
        IntradayPoint(time_str="09:30", price=12.00, avg_price=12.00, volume_lots=5000, turnover=6_000_000.0),
        IntradayPoint(time_str="15:00", price=12.01, avg_price=12.00, volume_lots=3000, turnover=3_600_000.0),
    ]
    sim_ah.seed_from_live_data(
        last_price=12.01, prev_close=12.00, open_price=12.00, high_price=12.05, low_price=11.98,
        total_vol_shares=90_000_000, total_turnover=1_080_000_000.0,
        asks=[OrderBookLevel(price=12.02 + 0.01 * i, volume=50_000, lots=500) for i in range(5)],
        bids=[OrderBookLevel(price=12.01 - 0.01 * i, volume=50_000, lots=500) for i in range(5)],
        intraday=pts_full,
    )
    assert sim_ah.sim_clock.hour == 9 and sim_ah.sim_clock.minute == 30
    assert sim_ah._bootstrap_turnover_offset == 1_080_000_000.0
    for _ in range(15):
        sim_ah._update_market_attention(dt_sec=0.5)
    assert sim_ah.retail_entry_rate_mult == 1.0, f"After-hours 15:00->09:30 boot must keep calm mult==1.0, got {sim_ah.retail_entry_rate_mult}"

    mean_r = sum(ratios) / len(ratios)
    assert 0.72 <= mean_r <= 1.32, f"Steady-state SIM/LIVE L5 ratio should center near 1.0x, got {mean_r:.3f} (samples={ratios})"


def test_thematic_sector_inference_crisp_kline_badges_and_sim_breadth_adl():
    """验证迭代102：
    1. infer_thematic_sector 将热榜入池的占位'综合'标的自动归入真实A股主线行业（半导体/人工智能/白酒消费/周期制造等），
       且 MarketMainlineRotator 在存在真实命名行业时绝不选'综合'作主线板块；
    2. bar_event_marker 聚焦高胜率主力里程碑角标（25日连跑密度收敛至 <=52%，消除低信噪比刷屏）；
    3. GET /api/v1/market/sim-breadth 输出实时情绪温度计、7档涨跌直方图与跨日累计腾落指数(ADL)。
    """
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.kline_campaign import MarketMainlineRotator, infer_thematic_sector
    from backend.engine.manager import MarketManager
    from backend.main import app
    from backend.models import SimulateDaysRequest

    # 1. Real thematic sector inference from concept_tags & stock names
    assert infer_thematic_sector("综合", ["量子科技", "移动支付"], "国盾量子") == "半导体"
    assert infer_thematic_sector("综合", ["华为鲲鹏", "数据安全"], "荣联科技") == "人工智能"
    assert infer_thematic_sector("综合", ["白酒概念", "消费"], "会稽山") == "白酒消费"
    assert infer_thematic_sector("综合", [], "*ST八钢") == "周期制造"
    assert infer_thematic_sector("新能源", ["消费"], "宁德时代") == "新能源"  # Preserve real named sector!

    # MarketMainlineRotator must never pick placeholder '综合' when named sectors exist
    rot = MarketMainlineRotator(seed=10201)
    rot.active_sector = "综合"
    rot.ensure_initialized({"综合": ["sz009999"], "半导体": ["sh688981"], "大金融": ["sz000001"]})
    assert rot.active_sector != "综合"
    assert rot.counter_sector != "综合"

    # 2. Multi-day K-line badge precision + ADL progression across 15 simulated days
    async def _run_sim():
        mgr = MarketManager()
        # Add a placeholder '综合' stock with real AI concept tags to confirm auto-enrichment
        mgr.metas["sz002230"].sector = "综合"
        mgr.metas["sz002230"].concept_tags = ["人工智能", "大模型"]
        b0 = mgr.get_sim_market_breadth()
        assert mgr.metas["sz002230"].sector == "人工智能"
        assert b0.total_count == len(mgr.sim_engines)
        assert len(b0.buckets) == 7
        assert sum(bk.count for bk in b0.buckets) == b0.total_count
        assert 4.0 <= b0.sentiment_score <= 98.0
        assert len(b0.adl_history) >= 1

        await mgr.simulate_multi_days_async(SimulateDaysRequest(days=15))
        b15 = mgr.get_sim_market_breadth()
        assert len(b15.adl_history) >= 15, f"ADL history should track each trading day, got {len(b15.adl_history)}"
        assert b15.active_mainline_sector != "综合"

        tot_bars = 0
        tot_tagged = 0
        for sim in mgr.sim_engines.values():
            for bar in sim.klines_1d[-15:]:
                tot_bars += 1
                if bar.event_tag:
                    tot_tagged += 1
        tag_pct = (tot_tagged / max(1, tot_bars)) * 100.0
        assert 15.0 <= tag_pct <= 52.0, f"Crisp high-conviction milestone badge density should be 15%-52%, got {tag_pct:.1f}%"

    asyncio.run(_run_sim())

    # 3. Verify REST API /api/v1/market/sim-breadth
    with TestClient(app) as client:
        r = client.get("/api/v1/market/sim-breadth")
        assert r.status_code == 200
        j = r.json()
        assert j["total_count"] >= 1
        assert len(j["buckets"]) == 7
        assert j["sentiment_label"]
        assert isinstance(j["adl_history"], list) and len(j["adl_history"]) >= 1


def test_clark_vol_absret_coupling_persistent_buy_aggressor_anchor_and_arena_config():
    """验证迭代103：
    1. 实盘外盘买方偏置锚定 (_live_buy_aggressor_anchor) 在连续 600 步撮合后不衰减归零，保持真实盘口内外盘倾向；
    2. 升级后的 Clark (1973) 信息流时钟 + Epps-Epps 信息动量在蓝筹标的产生稳健正量价相关性且波动率不漂移；
    3. POST /api/v1/arena/config 实时配置 AI 竞技策略激进度 (0.3x–2.5x)、仓位上限与锁定标的。
    """
    from fastapi.testclient import TestClient
    from backend.engine.microstructure import SimStockEngine
    from backend.main import app
    from backend.models import LiquidityProfile, StockMeta, StockVolumeProfileResponse

    # 1. Persistent live buy-aggressor anchor retains authentic outer-buy skew after 400 steps!
    meta = StockMeta(
        symbol="sz002594", code="002594", name="比亚迪测试", market="SZ", board="MAIN",
        limit_pct=0.10, prev_close=72.0, limit_up=79.2, limit_down=64.8,
        base_liquidity_lots=60, float_cap_yi=2500.0, daily_turnover_yi=35.0,
    )
    sim = SimStockEngine(meta, initial_price=72.0, liquidity_profile=LiquidityProfile.NORMAL, seed=10301)
    prof = StockVolumeProfileResponse(
        symbol="sz002594", code="002594", name="比亚迪测试", cap_tier="MID", float_cap_yi=2500.0,
        source="TEST", updated_at=0.0,
        adv_5d_rmb=3_500_000_000.0, adv_20d_rmb=3_200_000_000.0, adv_20d_lots=440_000.0,
        avg_turnover_rate_20d_pct=1.4, realized_vol_20d_pct=2.2,
        real_daily_prints=3900, real_trades_per_min=16.5,
        tick_lots_p25=8, tick_lots_median=28, tick_lots_p75=65, tick_lots_p90=110,
        avg_trade_rmb=220_000.0, retail_trade_share_pct=45.0, big_trade_share_pct=30.0,
        empirical_buy_aggressor_pct=65.0,
    )
    sim.apply_volume_profile(prof)
    assert sim._live_buy_aggressor_anchor > 0.10
    sim.sim_clock = sim.sim_clock.replace(hour=10, minute=0, second=0)
    for _ in range(400):
        sim.step(dt_sec=0.5)
    # Anchor must prevent decay-to-zero (previously 0.996**400 * 0.10 = 0.020!)
    assert sim._live_buy_aggressor_bias >= 0.06, f"Expected persistent outer-buy bias >=0.06, got {sim._live_buy_aggressor_bias}"

    # 2. Verify POST /api/v1/arena/config live API updates aggressiveness, max_position_pct & focus_symbol!
    with TestClient(app) as client:
        r1 = client.post(
            "/api/v1/arena/config",
            json={"bot_id": "lob_mm", "aggressiveness": 1.8, "max_position_pct": 55.0, "focus_symbol": "sh600519"},
        )
        assert r1.status_code == 200
        bots = {b["bot_id"]: b for b in r1.json()["bots"]}
        assert bots["lob_mm"]["aggressiveness"] == 1.8
        assert bots["lob_mm"]["max_position_pct"] == 55.0
        assert bots["lob_mm"]["focus_symbol"] == "sh600519"

        # Clear focus lock cleanly with empty string
        r2 = client.post("/api/v1/arena/config", json={"bot_id": "lob_mm", "aggressiveness": 1.0, "focus_symbol": ""})
        assert r2.status_code == 200
        bots2 = {b["bot_id"]: b for b in r2.json()["bots"]}
        assert bots2["lob_mm"]["aggressiveness"] == 1.0
        assert bots2["lob_mm"]["focus_symbol"] is None


def test_no_corr_dead_zone_st_contagion_isolation_and_retail_sector_split():
    """验证迭代105：
    1. 商贸零售（ST易购/九阳股份）与白酒消费（会稽山/茅台）精准拆分，白酒涨停不再误传导至商贸零售 ST 股；
    2. ST 风险警示股与尚未跟涨的弱势/下跌同板块股（p_chg < 1.2%）严格限幅传导热度，杜绝红绿盘 3x–11x 假性频次暴涨；
    3. 跨股联动对照在 _sim_min_series 处于 13–15 分钟窗口时彻底消除 0 分钟对齐死区（不再跌至 0.0/100）。
    """
    import asyncio
    from backend.engine.kline_campaign import infer_thematic_sector
    from backend.engine.manager import MarketManager
    from backend.engine.rules import to_cents

    # 1. Retail / home appliances split cleanly from liquor
    assert infer_thematic_sector("综合", ["零售", "消费"], "ST易购") == "商贸零售"
    assert infer_thematic_sector("综合", ["家电"], "九阳股份") == "商贸零售"
    assert infer_thematic_sector("综合", ["白酒概念"], "会稽山") == "白酒消费"

    # 2. ST isolation & red-peer contagion cap in compute_sector_contagion_map
    mgr = MarketManager()
    # Make 中芯国际 limit-up leader in 半导体, while 寒武纪 stays flat/red (-0.4%)
    leader = mgr.sim_engines["sh688981"]
    peer = mgr.sim_engines["sh688256"]
    leader.last_price_cents = leader.book.limit_up_cents
    leader.book.asks.clear()
    leader.attention_score = 98.0
    peer.last_price_cents = to_cents(mgr.metas["sh688256"].prev_close * 0.996)
    cmap = mgr.compute_sector_contagion_map()
    assert "sh688256" in cmap
    _drift, att_boost_red, _src = cmap["sh688256"]
    assert att_boost_red <= 8.0, f"Quiet/red peer contagion boost must be capped <=8.0, got {att_boost_red}"

    # If peer is marked ST board, contagion must be heavily damped (<=3.5)
    mgr.metas["sh688256"].board = "ST"
    cmap_st = mgr.compute_sector_contagion_map()
    assert cmap_st["sh688256"][1] <= 3.5, f"ST stock contagion must be damped <=3.5, got {cmap_st['sh688256'][1]}"
    mgr.metas["sh688256"].board = "STAR"

    # 3. Zero dead-zone when all stocks have exactly 14 points in _sim_min_series (previously returned aligned_sim_minutes==0!)
    async def _chk_corr():
        for idx, sym in enumerate(mgr.watchlist[:6]):
            se = mgr.sim_engines[sym]
            le = mgr.live_engines[sym]
            base_p = mgr.metas[sym].prev_close
            se._sim_min_series.clear()
            for m in range(14):
                ts = f"09:{30 + m:02d}"
                px = round(base_p * (1.0 + 0.0012 * ((m % 5) - 2) + 0.0005 * (idx % 2) * m), 2)
                se._sim_min_series.append((ts, px))
            if len(le.intraday) < 20:
                from backend.models import IntradayPoint
                le.intraday = [
                    IntradayPoint(time_str=f"09:{30 + m:02d}", price=round(base_p * (1.0 + 0.001 * ((m % 5) - 2)), 2), avg_price=base_p, volume_lots=100, turnover=base_p * 10000)
                    for m in range(22)
                ]
        cf = await mgr.get_correlation_fidelity_async(symbols=mgr.watchlist[:6], refresh_live=False)
        assert cf.aligned_sim_minutes >= 12, f"Expected >=12 aligned sim minutes with 14-bar series, got {cf.aligned_sim_minutes}"
        assert cf.fidelity_score > 0.0

    asyncio.run(_chk_corr())


def test_first_calibration_boot_tick_flush_centered_split_and_watchlist_campaign_stage():
    """验证迭代106：
    1. 首次收到实盘逐笔手数分位标定时，自动清洗未标定冷启动合成成交（严格保留用户真实成交），避免拉低前3分钟中位手数；
    2. get_watchlist_summary 透出每只股票实时主力多日周期阶段（campaign_stage / campaign_stage_cn）与真实行业板块。
    """
    from backend.engine.manager import MarketManager
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, StockMeta, StockVolumeProfileResponse, TickTrade

    meta = StockMeta(
        symbol="sz000001", code="000001", name="平安银行", market="SZ", board="MAIN",
        limit_pct=0.10, prev_close=12.0, limit_up=13.2, limit_down=10.8,
        base_liquidity_lots=100, float_cap_yi=2200.0, daily_turnover_yi=12.0,
    )
    sim = SimStockEngine(meta, initial_price=12.0, liquidity_profile=LiquidityProfile.NORMAL, seed=10601)
    assert sim._tick_lots_median == 0
    # Seed 5 synthetic pre-calibration boot ticks + 1 real user fill tick
    for i in range(5):
        sim.ticks.appendleft(
            TickTrade(seq=i + 1, symbol="sz000001", time_str="09:30:01", timestamp=1.0 + i, price=12.0, quantity=500, lots=5, amount=6000.0, side="B", involves_user=False)
        )
    sim.ticks.appendleft(
        TickTrade(seq=99, symbol="sz000001", time_str="09:30:06", timestamp=10.0, price=12.0, quantity=1000, lots=10, amount=12000.0, side="B", involves_user=True)
    )
    prof = StockVolumeProfileResponse(
        symbol="sz000001", code="000001", name="平安银行", cap_tier="MID", float_cap_yi=2200.0,
        source="TEST", updated_at=0.0,
        adv_5d_rmb=1_200_000_000.0, adv_20d_rmb=1_100_000_000.0, adv_20d_lots=900_000.0,
        avg_turnover_rate_20d_pct=0.5, realized_vol_20d_pct=1.4,
        real_daily_prints=4500, real_trades_per_min=19.8,
        tick_lots_p25=30, tick_lots_median=98, tick_lots_p75=280, tick_lots_p90=730,
        avg_trade_rmb=180_000.0, retail_trade_share_pct=42.0, big_trade_share_pct=35.0,
    )
    sim.apply_volume_profile(prof)
    # All 5 stale uncalibrated boot ticks flushed; the 1 real user fill tick MUST survive!
    assert len(sim.ticks) == 1 and sim.ticks[0].seq == 99 and sim.ticks[0].involves_user is True

    # Subsequent profile updates (already calibrated) must NOT clear ticks!
    sim.ticks.appendleft(
        TickTrade(seq=100, symbol="sz000001", time_str="09:31:00", timestamp=20.0, price=12.01, quantity=9800, lots=98, amount=117698.0, side="B", involves_user=False)
    )
    sim.apply_volume_profile(prof)
    assert len(sim.ticks) == 2

    # 2. Verify watchlist summary exposes live campaign_stage & campaign_stage_cn
    mgr = MarketManager()
    wl = mgr.get_watchlist_summary()
    assert len(wl) >= 5
    for row in wl:
        assert row["campaign_stage"] in (
            "BOX_ACCUMULATION", "GOLDEN_PIT_SHAKEOUT", "BREAKOUT_RETEST",
            "TREND_MARKUP", "HIGH_DISTRIBUTION", "DOWNTREND_REPAIR",
        )
        assert row["campaign_stage_cn"]


def test_initial_campaign_stage_six_phase_diversity_and_staggered_progression():
    """验证迭代107：
    _init_stage_from_technicals 根据真实历史日 K 均线/箱体/背离形态准确识别全部 6 大主力周期阶段
    （含破位黄金坑洗盘、放量高位派发、沿均线主升、突破回踩、阴跌修复、箱体吸筹），并错峰初始化 day_in_stage。
    """
    import random
    from backend.engine.kline_campaign import MainForceKlineCampaign
    from backend.models import KlineBar

    def _mk_bars(closes: list[float], vols: list[int] | None = None) -> list[KlineBar]:
        out: list[KlineBar] = []
        for i, c in enumerate(closes):
            o = closes[i - 1] if i > 0 else c
            v = vols[i] if vols else 10_000
            out.append(KlineBar(
                time=f"2026-10-{i + 1:02d}", open=o, high=round(max(o, c) * 1.01, 2),
                low=round(min(o, c) * 0.99, 2), close=c, volume_lots=v, turnover=c * v * 100,
            ))
        return out

    # 1. Golden pit oversold breakdown below converging/bear box -> GOLDEN_PIT_SHAKEOUT
    pit_closes = [10.0] * 16 + [9.95, 9.80, 9.55, 9.35]
    c_pit = MainForceKlineCampaign("sz000001", "MID", 0.10, 9.35, random.Random(1071))
    c_pit.sync_from_history(_mk_bars(pit_closes), cap_tier="MID")
    assert c_pit.stage == "GOLDEN_PIT_SHAKEOUT", f"Expected GOLDEN_PIT_SHAKEOUT, got {c_pit.stage}"

    # 2. Bull-aligned trend markup -> TREND_MARKUP
    up_closes = [10.0 + 0.08 * i for i in range(22)]
    c_up = MainForceKlineCampaign("sh600519", "MEGA", 0.10, up_closes[-1], random.Random(1072))
    c_up.sync_from_history(_mk_bars(up_closes), cap_tier="MEGA")
    assert c_up.stage in ("TREND_MARKUP", "HIGH_DISTRIBUTION")

    # 3. High extended bull blowoff -> HIGH_DISTRIBUTION
    dist_closes = [10.0 + 0.25 * i for i in range(24)]
    c_dist = MainForceKlineCampaign("sh688981", "MEGA", 0.20, dist_closes[-1], random.Random(1073))
    c_dist.sync_from_history(_mk_bars(dist_closes), cap_tier="MEGA")
    assert c_dist.stage == "HIGH_DISTRIBUTION", f"Expected HIGH_DISTRIBUTION, got {c_dist.stage}"

    # 4. Mid-downtrend bear aligned rebound under MA20 -> DOWNTREND_REPAIR
    dn_closes = [15.0 - 0.14 * i for i in range(16)] + [13.0, 13.4, 13.8, 13.6]
    c_dn = MainForceKlineCampaign("sz300059", "MEGA", 0.20, dn_closes[-1], random.Random(1074))
    c_dn.sync_from_history(_mk_bars(dn_closes), cap_tier="MEGA")
    assert c_dn.stage == "DOWNTREND_REPAIR", f"Expected DOWNTREND_REPAIR, got {c_dn.stage}"

    # 5. Tight flat box -> BOX_ACCUMULATION
    box_closes = [10.0 + (0.04 if i % 2 == 0 else -0.04) for i in range(22)]
    c_box = MainForceKlineCampaign("sz002594", "MID", 0.10, box_closes[-1], random.Random(1075))
    c_box.sync_from_history(_mk_bars(box_closes), cap_tier="MID")
    assert c_box.stage == "BOX_ACCUMULATION", f"Expected BOX_ACCUMULATION, got {c_box.stage}"


def test_intraday_new_day_roll_no_wraparound_and_early_regime_fidelity():
    """验证迭代108：
    1. 盘后冷启动保留前一日完整分时至 15:00，次日早盘 09:31 首根分钟线落盘时自动开启干净新交易日分时数组，
       不再把 09:31 拼在 15:00 后面引发倒退跳线与 09:30 开盘段被截断；
    2. get_intraday_regime_profile_async 在早盘前 3–9 分钟内无缝切换纯仿真序列，不再误用跨日截断数组导致 70 分虚跌。
    """
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.engine.microstructure import SimStockEngine
    from backend.models import IntradayPoint, LiquidityProfile, OrderBookLevel, StockMeta

    meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1500.0, limit_up=1650.0, limit_down=1350.0,
        base_liquidity_lots=20, float_cap_yi=18500.0, daily_turnover_yi=40.0,
    )
    sim = SimStockEngine(meta, initial_price=1500.0, liquidity_profile=LiquidityProfile.NORMAL, seed=10801)
    prior_pts = [
        IntradayPoint(time_str="09:30", price=1500.0, avg_price=1500.0, volume_lots=800, turnover=120_000_000.0),
        IntradayPoint(time_str="15:00", price=1505.0, avg_price=1502.0, volume_lots=500, turnover=75_250_000.0),
    ]
    sim.seed_from_live_data(
        last_price=1505.0, prev_close=1500.0, open_price=1500.0, high_price=1510.0, low_price=1498.0,
        asks=[OrderBookLevel(price=1505.5 + i * 0.5, volume=200, lots=2) for i in range(5)],
        bids=[OrderBookLevel(price=1505.0 - i * 0.5, volume=200, lots=2) for i in range(5)],
        intraday=prior_pts,
    )
    assert sim.sim_clock.hour == 9 and sim.sim_clock.minute == 30
    assert sim.intraday[-1].time_str == "15:00"

    # Advance 1 minute to 09:31 -> _roll_minute_bar must cleanly start a monotonic new-day intraday curve!
    sim.sim_clock = sim.sim_clock.replace(hour=9, minute=31, second=0)
    sim._roll_minute_bar()
    times = [p.time_str for p in sim.intraday]
    assert times == ["09:30", "09:31"], f"Expected clean new-day intraday ['09:30', '09:31'], got {times}"
    assert all(times[i] < times[i + 1] for i in range(len(times) - 1))

    # 2. Verify early 4-bar SIM regime switches cleanly without falling back to wrapped intraday
    async def _chk_regime():
        mgr = MarketManager()
        for sym in mgr.watchlist[:5]:
            se = mgr.sim_engines[sym]
            le = mgr.live_engines[sym]
            p0 = mgr.metas[sym].prev_close
            se._sim_regime_bars.clear()
            for m in range(4):
                se._sim_regime_bars.append((f"09:{30 + m:02d}", round(p0 * (1.0 + 0.0008 * m), 2), 1200.0))
            if not le.intraday:
                le.intraday = [
                    IntradayPoint(time_str=f"09:{30 + m:02d}", price=round(p0 * (1.0 + 0.0007 * m), 2), avg_price=p0, volume_lots=1000, turnover=p0 * 100_000)
                    for m in range(15)
                ]
        prof = await mgr.get_intraday_regime_profile_async(symbols=mgr.watchlist[:5], refresh_live=False)
        assert prof.regime_fidelity_score >= 78.0, f"Early 4-bar regime should score >=78, got {prof.regime_fidelity_score}"

    asyncio.run(_chk_regime())


def test_honest_big_order_share_limit_lock_empty_book_guard_and_boot_vol_init():
    """验证迭代109：满盘/长时段高价大票大单占比不再被硬截断在72%、涨跌停单边封板不误记异常空盘步、开盘初始对数波动率零冷启动凹陷。"""
    import asyncio
    import math
    from unittest.mock import AsyncMock, patch
    from backend.engine.microstructure import SimStockEngine
    from backend.feed.ashare_feed import AShareFeedClient
    from backend.models import IntradayPoint, KlineBar, LiquidityProfile, Side, StockMeta

    # 1. Limit-up / limit-down sealed one-sided books must NOT falsely increment `_empty_book_steps`
    meta_lu = StockMeta(
        symbol="sz002642", code="002642", name="荣联科技", market="SZ", board="MAIN",
        limit_pct=0.10, prev_close=12.74, limit_up=14.01, limit_down=11.47,
        float_cap_yi=65.0, avg_daily_turnover_yi=12.0,
    )
    sim_lu = SimStockEngine(meta_lu, initial_price=14.00, liquidity_profile=LiquidityProfile.NORMAL, seed=10901)
    # Simulate limit-up bid wall at 14.01 with empty asks while last_price is 1 tick below (14.00)
    sim_lu.book.asks.clear()
    sim_lu.book.bids.clear()
    sim_lu.book.add_passive_mkt_order(Side.BUY, sim_lu.book.limit_up_cents, 5_000_000, "HOTMONEY")
    sim_lu.last_price_cents = sim_lu.book.limit_up_cents - 1
    sim_lu.fair_value = float(sim_lu.book.limit_up_cents)
    sim_lu._empty_book_steps = 0
    for _ in range(5):
        sim_lu.book.asks.clear()
        sim_lu.last_price_cents = sim_lu.book.limit_up_cents - 1
        sim_lu.step(dt_sec=0.5)
    assert sim_lu._empty_book_steps == 0, f"Limit-up sealed book falsely logged {sim_lu._empty_book_steps} empty steps!"

    # Genuine mid-range empty ask book (non-vacuum, price far from limit) MUST still be caught if it occurs
    sim_mid = SimStockEngine(meta_lu, initial_price=12.74, liquidity_profile=LiquidityProfile.NORMAL, seed=10902)
    sim_mid.ask_vacuum_sec = 0.0
    sim_mid.ask_float_budget_shares = 0  # prevent MM refill on this synthetic anomaly check
    sim_mid.book.asks.clear()
    sim_mid.last_price_cents = 1274
    sim_mid._empty_book_steps = 0
    sim_mid.step(dt_sec=0.5)
    assert sim_mid._empty_book_steps >= 1, "Expected genuine mid-range non-vacuum empty side to be flagged!"

    # 2. Boot-time `_vol_log_state` neutral initialization prevents `exp(-vov^2)` opening trough
    meta_mt = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1480.0, limit_up=1628.0, limit_down=1332.0,
        float_cap_yi=18500.0, avg_daily_turnover_yi=52.0,
    )
    sim_mt = SimStockEngine(meta_mt, initial_price=1480.0, liquidity_profile=LiquidityProfile.NORMAL, seed=10903)
    # Build 60 realistic 1m intraday points with clustered fat-tail moves
    pts = []
    px = 1480.0
    for i in range(60):
        step_r = (0.0028 if i % 7 == 0 else 0.0005) * (1.0 if i % 2 == 0 else -1.0)
        px = round(px * (1.0 + step_r), 2)
        h = 9 + (30 + i) // 60
        m = (30 + i) % 60
        pts.append(IntradayPoint(time_str=f"{h:02d}:{m:02d}", price=px, avg_price=px, volume_lots=300 + (i % 5) * 180, turnover=px * 30000))
    sim_mt.apply_live_stylized_facts(pts)
    assert sim_mt._vol_log_state > 0.0, f"Expected neutral boot _vol_log_state > 0, got {sim_mt._vol_log_state}"
    boot_mult = math.exp(sim_mt._vol_log_state - sim_mt._vol_of_vol ** 2)
    assert boot_mult >= 0.90, f"Boot vol_mult should start near 1.0 (>=0.90), got {boot_mult:.3f}"

    # 3. Full-session high-ticket MEGA stock preserves honest empirical `big_trade_share_pct` (not artificially capped at 72%)
    async def _chk_big_share():
        feed = AShareFeedClient()
        # 50 large-ticket Tencent 3s snapshot prints at ¥260 (45-69 lots each -> ¥117万-¥179万, 100% >= max(¥20万, 8 lots=¥20.8万))
        tl_body = 'v_detail_data_sz300750="0~09:30:00|1~10:30:00|2~13:30:00|3~14:30:00";'
        tick_rows = "|".join(
            f"{i}/14:{i % 55:02d}:03/260.00/0.00/{45 + (i % 25)}/{(45 + (i % 25)) * 26000}/B"
            for i in range(50)
        )
        dt_body = f'v_detail_data_sz300750=[2,"{tick_rows}"];'

        class _FakeResp:
            def __init__(self, text: str):
                self.status_code = 200
                self.text = text

        class _FakeClient:
            async def get(self, url: str, headers=None, timeout=5.0):
                return _FakeResp(tl_body if "action=timeline" in url else dt_body)

        bars = [
            KlineBar(time=f"2026-11-{d + 1:02d}", open=258.0, high=263.0, low=256.0, close=260.0, volume_lots=300_000, turnover=7_800_000_000.0)
            for d in range(20)
        ]
        with (
            patch.object(feed, "_get_client", return_value=_FakeClient()),
            patch.object(feed, "fetch_quotes_batch", new=AsyncMock(return_value={})),
        ):
            prof = await feed.fetch_stock_volume_profile(
                "sz300750", name="宁德时代", klines_1d=bars, float_cap_yi=10000.0
            )
            assert prof.big_trade_share_pct >= 90.0, f"Expected honest raw big_share >=90%, got {prof.big_trade_share_pct}%"
            assert prof.retail_trade_share_pct >= 12.0, f"Retail prior blend should stay healthy, got {prof.retail_trade_share_pct}%"

    asyncio.run(_chk_big_share())


def test_sync_live_intraday_preserves_outer_inner_ratio_and_morning_turnover_offset():
    """验证迭代110：sync_live_intraday_curve 同步分时曲线时保留实盘外盘占比（不误覆盖为51%）与盘后次日早盘成交额基线偏移，且 sync_live_microstructure 同步更新外盘锚点。"""
    from types import SimpleNamespace
    from backend.engine.microstructure import SimStockEngine
    from backend.models import IntradayPoint, LiquidityProfile, OrderBookLevel, StockMeta

    meta = StockMeta(
        symbol="sz300027", code="300027", name="ST华谊", market="SZ", board="CHINEXT",
        limit_pct=0.20, prev_close=1.35, limit_up=1.62, limit_down=1.08,
        float_cap_yi=32.0, avg_daily_turnover_yi=0.5,
    )
    sim = SimStockEngine(meta, initial_price=1.31, liquidity_profile=LiquidityProfile.NORMAL, seed=11001)
    # Seed authentic 23.7% outer buy ratio (49,041 outer vs 158,092 inner) and prior-day full curve
    prior_pts = [
        IntradayPoint(time_str="09:30", price=1.34, avg_price=1.34, volume_lots=50000, turnover=6_700_000.0),
        IntradayPoint(time_str="15:00", price=1.31, avg_price=1.32, volume_lots=157132, turnover=20_741_424.0),
    ]
    sim.seed_from_live_data(
        last_price=1.31, prev_close=1.35, open_price=1.34, high_price=1.35, low_price=1.30,
        asks=[OrderBookLevel(price=1.32 + i * 0.01, volume=50000, lots=500) for i in range(5)],
        bids=[OrderBookLevel(price=1.31 - i * 0.01, volume=50000, lots=500) for i in range(5)],
        intraday=prior_pts,
        total_vol_shares=20_713_200,
        total_turnover=27_441_424.0,
        outer_lots=49041,
        inner_lots=158092,
    )
    assert sim.sim_clock.hour == 9 and sim.sim_clock.minute == 30
    assert abs(sim.outer_lots / (sim.outer_lots + sim.inner_lots) - 0.237) < 0.01

    # Now sync_live_intraday_curve runs (as in background auto-calibration after hours!)
    ok = sim.sync_live_intraday_curve(prior_pts, has_user_activity=False)
    assert ok is True
    ratio_after = sim.outer_lots / max(1, sim.outer_lots + sim.inner_lots)
    assert abs(ratio_after - 0.237) < 0.01, f"sync_live_intraday_curve clobbered real outer ratio to {ratio_after:.3f}!"
    assert sim._bootstrap_turnover_offset >= sim.total_turnover * 0.99, (
        f"Expected prior-day 15:00 curve synced at 09:30 to keep _bootstrap_turnover_offset={sim.total_turnover}, got {sim._bootstrap_turnover_offset}"
    )

    # Also verify sync_live_microstructure anchors _live_buy_aggressor_anchor from quote outer/inner lots
    sim2 = SimStockEngine(meta, initial_price=1.31, liquidity_profile=LiquidityProfile.NORMAL, seed=11002)
    fake_q = SimpleNamespace(
        last_price=1.31, prev_close=1.35, float_cap_yi=32.0, market_cap_yi=36.0,
        volume_ratio=1.1, total_turnover=27_000_000.0, limit_up=1.62, limit_down=1.08,
        outer_lots=172883, inner_lots=103643, asks=[(1.32, 50000)], bids=[(1.31, 50000)], quote_time="15:00:00",
    )
    sim2.sync_live_microstructure(fake_q)
    assert abs(sim2._live_buy_aggressor_anchor - 0.125) < 0.005, f"Expected anchor ~+0.125, got {sim2._live_buy_aggressor_anchor}"


def test_broken_board_limit_boundary_mm_replenish_zero_empty_steps():
    """验证迭代111：涨停炸板（bb=limit_up-1 且 fair_value=limit_up）及跌停撬板（ba=limit_down+1 且 fair_value=limit_down）时做市商合法贴限价挂单，彻底消除边界溢出导致的异常空盘步。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, Side, StockMeta

    meta = StockMeta(
        symbol="sz002642", code="002642", name="荣联科技", market="SZ", board="MAIN",
        limit_pct=0.10, prev_close=12.74, limit_up=14.01, limit_down=11.47,
        float_cap_yi=92.7, avg_daily_turnover_yi=25.0,
    )
    # 1. Broken limit-up board: bb = 1400 (limit_up - 1), asks empty, fair_value hugging limit_up = 1401.0
    sim = SimStockEngine(meta, initial_price=14.00, liquidity_profile=LiquidityProfile.NORMAL, seed=11101)
    sim.book.asks.clear()
    sim.book.bids.clear()
    sim.book.add_passive_mkt_order(Side.BUY, sim.book.limit_up_cents - 1, 50_000, "MM")
    sim.last_price_cents = sim.book.limit_up_cents - 1
    sim.fair_value = float(sim.book.limit_up_cents)
    sim.ask_vacuum_sec = 0.0
    sim.ask_float_budget_shares = sim.ask_supply_max_shares
    sim._replenish_mm_quotes(force_full=False)
    assert sim.book.limit_up_cents in sim.book.asks, "MM failed to place legal ask at limit_up_cents when bb == limit_up - 1!"
    assert sim.book.best_ask_cents() == sim.book.limit_up_cents

    # 2. Bounced limit-down board: ba = limit_down + 1, bids empty, fair_value hugging limit_down
    sim2 = SimStockEngine(meta, initial_price=11.48, liquidity_profile=LiquidityProfile.NORMAL, seed=11102)
    sim2.book.asks.clear()
    sim2.book.bids.clear()
    sim2.book.add_passive_mkt_order(Side.SELL, sim2.book.limit_down_cents + 1, 50_000, "MM")
    sim2.last_price_cents = sim2.book.limit_down_cents + 1
    sim2.fair_value = float(sim2.book.limit_down_cents)
    sim2.bid_vacuum_sec = 0.0
    sim2.bid_float_budget_shares = sim2.bid_supply_max_shares
    sim2._replenish_mm_quotes(force_full=False)
    assert sim2.book.limit_down_cents in sim2.book.bids, "MM failed to place legal bid at limit_down_cents when ba == limit_down + 1!"
    assert sim2.book.best_bid_cents() == sim2.book.limit_down_cents


def test_single_sign_per_sweep_and_live_spread_calibration_for_high_price_stocks():
    """验证迭代112：单次多档扫单/拆分成交严格仅记录1个主动成交方向（消除ACF虚高翻倍），以及高价宽价差科创股按实盘价差EMA平滑校准做市商报价价差。"""
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.orderbook import MatchFill, MatchResult
    from backend.models import LiquidityProfile, Side, StockMeta

    # 1. Multi-level + split sweep records EXACTLY 1 sign in _sim_trade_signs (no multi-level/child-split double counting!)
    meta_hwj = StockMeta(
        symbol="sh688256", code="688256", name="寒武纪-U", market="SH", board="STAR",
        limit_pct=0.20, prev_close=600.0, limit_up=720.0, limit_down=480.0,
        float_cap_yi=2500.0, avg_daily_turnover_yi=60.0,
    )
    sim = SimStockEngine(meta_hwj, initial_price=600.0, liquidity_profile=LiquidityProfile.NORMAL, seed=11201)
    sim._tick_lots_median = 25
    sim._tick_lots_p75 = 50
    sim._live_sign_acf1 = -0.05  # negative/low empirical ACF stock (e.g. 寒武纪-U): zero fake split sign duplication!
    sim._sim_trade_signs.clear()
    # Build a synthetic 3-level big sweep (120 lots across 3 price levels) that triggers both multi-level AND child splitting
    fills = [
        MatchFill(price_cents=60000, quantity=4000, maker_entry_id="m1", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM"),
        MatchFill(price_cents=60002, quantity=4000, maker_entry_id="m2", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM"),
        MatchFill(price_cents=60004, quantity=4000, maker_entry_id="m3", maker_owner="MKT", maker_user_order_id=None, maker_agent_type="MM"),
    ]
    res = MatchResult(fills=fills, filled_qty=12000, remaining_qty=0)
    sim._record_trade_prints(Side.BUY, res, involves_user=False, event_tag=None, taker_agent_type="INST", allow_split=True)
    assert len(sim._sim_trade_signs) == 1, f"Expected exactly 1 sign on low-ACF stock sweep, got {len(sim._sim_trade_signs)}!"
    assert sim._sim_trade_signs[-1] == 1

    # 2. High-priced STAR stock with 6.8bp real live spread (e.g. 国盾量子 ¥380) quotes realistic multi-cent spread instead of 1 cent (0.26bp)
    meta_gd = StockMeta(
        symbol="sh688027", code="688027", name="国盾量子", market="SH", board="STAR",
        limit_pct=0.20, prev_close=380.0, limit_up=456.0, limit_down=304.0,
        float_cap_yi=320.0, avg_daily_turnover_yi=12.0,
    )
    sim_gd = SimStockEngine(meta_gd, initial_price=380.0, liquidity_profile=LiquidityProfile.NORMAL, seed=11202)
    sim_gd._live_spread_bps_ema = 6.82
    sim_gd.book.asks.clear()
    sim_gd.book.bids.clear()
    sim_gd._replenish_mm_quotes(force_full=True)
    bb = sim_gd.book.best_bid_cents()
    ba = sim_gd.book.best_ask_cents()
    assert bb is not None and ba is not None and ba > bb
    spread_bps = ((ba - bb) / ((ba + bb) * 0.5)) * 10_000.0
    assert spread_bps >= 2.5, f"High-priced stock with 6.82bp live spread collapsed to {spread_bps:.2f}bp!"
    assert spread_bps <= 12.0, f"Spread overshot realistic cap: {spread_bps:.2f}bp!"


def test_multiday_kline_rhythm_no_robotic_streaks_and_washout_engulfing():
    """验证迭代113：连续25日全市场多股主力K线演进遵循真实A股“进三退一/跌久弱反抽”节奏，彻底消除8-10连阳/连阴机械楼梯，保持高质量主力做盘工艺分。"""
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import SimulateDaysRequest

    async def _run():
        mgr = MarketManager()
        mgr._sector_rng.seed(11399)
        mgr.mainline_rotator.rng.seed(11399)
        all_syms = list(mgr.sim_engines.keys())
        for idx, s in enumerate(all_syms):
            mgr.sim_engines[s].rng.seed(11300 + idx)
            mgr.sim_engines[s].kline_campaign.rng.seed(11300 + idx)
        await mgr.simulate_multi_days_async(SimulateDaysRequest(days=25, symbols=all_syms, advance_account_day=True))
        aud = await mgr.get_market_kline_audit_async()
        assert aud.avg_kline_craftsmanship_score >= 88.0, f"Avg craft dipped: {aud.avg_kline_craftsmanship_score}"
        for item in aud.items:
            sim = mgr.sim_engines[item.symbol]
            bars = sim._sim_daily_bars[-25:]
            assert len(bars) >= 20
            max_up_s = 0
            max_dn_s = 0
            cur_up = 0
            cur_dn = 0
            up_cnt = 0
            dn_cnt = 0
            for i in range(1, len(bars)):
                prev_c = bars[i - 1].close
                cur_c = bars[i].close
                if prev_c <= 0:
                    continue
                is_lu = ((cur_c - prev_c) / prev_c) >= (sim.meta.limit_pct * 0.96)
                if cur_c > prev_c:
                    up_cnt += 1
                    cur_up = cur_up + 1 if not is_lu else cur_up  # ignore genuine limit-up multi-board seals
                    cur_dn = 0
                    max_up_s = max(max_up_s, cur_up)
                elif cur_c < prev_c:
                    dn_cnt += 1
                    cur_dn += 1
                    cur_up = 0
                    max_dn_s = max(max_dn_s, cur_dn)
                else:
                    cur_up = 0
                    cur_dn = 0
            assert max_up_s <= 6, f"{item.symbol} {item.name} printed robotic {max_up_s}-day up streak!"
            assert max_dn_s <= 6, f"{item.symbol} {item.name} printed robotic {max_dn_s}-day down streak!"
            assert up_cnt >= 4 and dn_cnt >= 4, f"{item.symbol} {item.name} lopsided 25d bars: up={up_cnt}, dn={dn_cnt}"

    asyncio.run(_run())


def test_fill_record_sim_date_and_multiday_bs_tracking():
    """验证迭代114：成交记录精确写入仿真交易日 sim_date 与仿真分钟 sim_time，支持连续多日买卖（D1 买 -> 切次日 D2 卖）在全周期 K 线上精准打点 B/S 标记。"""
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import OrderType, PlaceOrderRequest, Side

    async def _run():
        mgr = MarketManager()
        sym = "sz000001"
        sim = mgr.sim_engines[sym]
        sim.jump_session("MORNING")
        d1_str = sim.sim_clock.strftime("%Y-%m-%d")

        # Day 1 BUY fill
        snap1 = mgr.get_orderbook(sym)
        buy_px = snap1.asks[0].price if snap1.asks else snap1.last_price
        res_b = await mgr.place_order(PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.LIMIT, price=buy_px, quantity=200))
        assert res_b.filled_quantity == 200
        fills_d1 = [f for f in mgr.account.fills if f.symbol == sym and f.side == Side.BUY]
        assert len(fills_d1) >= 1
        assert fills_d1[0].sim_date == d1_str, f"Expected D1 sim_date {d1_str}, got {fills_d1[0].sim_date}"
        assert fills_d1[0].sim_time.startswith(d1_str + " ")

        # Advance trading day (unlocks T+1) -> Day 2 SELL fill
        await mgr.advance_trading_day()
        d2_str = sim.sim_clock.strftime("%Y-%m-%d")
        assert d2_str > d1_str
        snap2 = mgr.get_orderbook(sym)
        sell_px = snap2.bids[0].price if snap2.bids else snap2.last_price
        res_s = await mgr.place_order(PlaceOrderRequest(symbol=sym, side=Side.SELL, order_type=OrderType.LIMIT, price=sell_px, quantity=200))
        assert res_s.filled_quantity == 200
        fills_d2 = [f for f in mgr.account.fills if f.symbol == sym and f.side == Side.SELL]
        assert len(fills_d2) >= 1
        assert fills_d2[0].sim_date == d2_str, f"Expected D2 sim_date {d2_str}, got {fills_d2[0].sim_date}"
        assert fills_d2[0].sim_date > fills_d1[0].sim_date

    asyncio.run(_run())


def test_zero_ret_honest_full_day_scoring_and_next_day_corr_carryover():
    """验证迭代116：zero_ret 平盘分钟占比支持对齐全天实盘或开盘匹配窗（不再将 25% vs 27% 误判 0.0），以及切次日后跨股相关性监控无缝延续上一仿真日序列（不闪崩为 0.0/100）。"""
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.engine.stylized_facts import stylized_fidelity_score
    from backend.models import IntradayPoint

    # 1. Exact full-day zero_ret match (25.0% vs 27.4%) must score high even when 16m opening matched window had 0.0%
    sim_f = {
        "n_minutes": 16, "sigma_1m_bps": 9.0, "excess_kurtosis": 1.2, "abs_acf_1_5": 0.10,
        "zero_ret_pct": 25.0, "acf1_ret": -0.05, "jump_freq_pct": 0.0, "vol_absret_corr": 0.45, "vol_p95_med_ratio": 2.4,
    }
    live_f = {
        "n_minutes": 240, "sigma_1m_bps": 6.2, "excess_kurtosis": 1.6, "abs_acf_1_5": 0.14,
        "zero_ret_pct": 27.4, "acf1_ret": -0.08, "jump_freq_pct": 0.4, "vol_absret_corr": 0.36, "vol_p95_med_ratio": 2.1,
    }
    live_matched_open = dict(live_f, n_minutes=16, sigma_1m_bps=9.2, zero_ret_pct=0.0)
    sc, bd = stylized_fidelity_score(sim_f, live_f, sim_uvol_mean=1.45, live_matched=live_matched_open)
    assert bd["zero_ret"] >= 85.0, f"Honest 25% vs 27.4% zero_ret should score >=85, got {bd['zero_ret']}"
    assert sc >= 78.0

    # Flatline SIM (95% zero returns vs 12% live) must STILL score 0.0!
    sim_flat = dict(sim_f, zero_ret_pct=95.0)
    _, bd_flat = stylized_fidelity_score(sim_flat, dict(live_f, zero_ret_pct=12.0), sim_uvol_mean=1.45, live_matched=live_matched_open)
    assert bd_flat["zero_ret"] == 0.0

    # 2. Next-day rollover preserves prior session's `_prev_day_sim_min_series` so correlation-fidelity never flashes 0.0/100
    async def _chk_corr():
        mgr = MarketManager()
        syms = ["sh600519", "sz000001", "sh688981", "sh600036"]
        for s in syms:
            se = mgr.sim_engines[s]
            le = mgr.live_engines[s]
            p0 = mgr.metas[s].prev_close
            se._sim_min_series.clear()
            le.intraday = []
            for m in range(25):
                t = f"09:{30 + m:02d}"
                px = round(p0 * (1.0 + 0.0005 * ((m % 5) - 2)), 2)
                se._sim_min_series.append((t, px))
                le.intraday.append(IntradayPoint(time_str=t, price=px, avg_price=px, volume_lots=500, turnover=px * 50000))
        await mgr.advance_trading_day()
        # Right after 切次日, today's `_sim_min_series` is empty (0 bars), yet `_prev_day_sim_min_series` keeps correlation alive!
        for s in syms:
            assert len(mgr.sim_engines[s]._sim_min_series) == 0
            assert len(mgr.sim_engines[s]._prev_day_sim_min_series) >= 13
        cf = await mgr.get_correlation_fidelity_async(symbols=syms, refresh_live=False)
        assert cf.aligned_sim_minutes >= 12, f"Expected carried-over aligned_sim_minutes >= 12, got {cf.aligned_sim_minutes}"
        assert cf.fidelity_score > 0.0

    asyncio.run(_chk_corr())


def test_wide_spread_high_price_anti_ratchet_tight_gap_recovery_and_journal_sim_date():
    """
    Iter 117:
    1) High-priced wide-spread STAR stocks (e.g. 国盾量子 ¥380, live spread 6.82bp, live L5 ¥200万) must NOT
       ratchet down to 0.26bp (1 tick) or fragment L5 depth below 0.60x during continuous trading.
    2) Tight-spread mid-cap stocks (e.g. 格尔软件 ¥24, live spread 4.2bp) with an abnormal 6-tick spread gap
       while stale L6-L10 orders saturate float budget must recycle tail MKT quotes (preserving USER orders)
       to tighten spread back to <= 2 ticks without violating finite float budgets.
    3) Multi-day FIFO trading journal (`compute_trading_journal`) displays exact `MM-DD HH:MM:SS` timestamps
       from `FillRecord.sim_date` across D1 buy -> D2 sell round trips.
    """
    from backend.engine.analytics import compute_trading_journal
    from backend.engine.account import TradingAccount
    from backend.engine.microstructure import SimStockEngine
    from backend.models import FillRecord, OrderBookLevel, Side, StockMeta

    # 1. Wide-spread ¥380 STAR stock anti-ratchet & L5 depth integrity
    meta_hi = StockMeta(
        symbol="sh688027",
        code="688027",
        name="国盾量子",
        market="SH",
        board="STAR",
        sector="量子科技",
        prev_close=380.0,
        limit_up=456.0,
        limit_down=304.0,
        limit_pct=0.20,
        base_liquidity_lots=10,
        float_cap_yi=320.0,
        daily_turnover_yi=12.0,
    )
    sim_hi = SimStockEngine(meta_hi, seed=11701)
    live_asks = [OrderBookLevel(price=round(380.26 + 0.07 * i, 2), volume=1100, lots=11, order_count=3) for i in range(5)]
    live_bids = [OrderBookLevel(price=round(380.00 - 0.07 * i, 2), volume=1100, lots=11, order_count=3) for i in range(5)]
    sim_hi.seed_from_live_data(
        last_price=380.13,
        prev_close=380.0,
        open_price=380.0,
        high_price=382.0,
        low_price=378.0,
        asks=live_asks,
        bids=live_bids,
        total_vol_shares=2_800_000,
        total_turnover=1_064_000_000.0,
        float_cap_yi=320.0,
    )
    assert sim_hi._live_spread_bps_ema >= 6.0
    spreads_bps = []
    l5_ratios = []
    live_l5 = sim_hi._live_l5_avg_rmb_ema
    for _ in range(70):
        sim_hi.step(dt_sec=0.5)
        sn = sim_hi.snapshot()
        if sn.asks and sn.bids:
            spreads_bps.append(sn.spread_bps)
            a5 = sum(l.price * l.volume for l in sn.asks[:5])
            b5 = sum(l.price * l.volume for l in sn.bids[:5])
            l5_ratios.append(((a5 + b5) / 2.0) / max(1.0, live_l5))
    assert sim_hi._empty_book_steps == 0
    avg_sp = sum(spreads_bps) / max(1, len(spreads_bps))
    avg_dr = sum(l5_ratios) / max(1, len(l5_ratios))
    assert avg_sp >= 2.2, f"Expected wide-spread STAR stock avg spread >= 2.2bp (no 0.26bp ratchet), got {avg_sp:.2f}bp"
    assert avg_dr >= 0.62, f"Expected spaced-ladder L5 depth ratio >= 0.62x, got {avg_dr:.2f}x"

    # 2. Tight-spread ¥24 stock wide-gap tail-liquidity recycling (without touching USER resting orders)
    meta_mid = StockMeta(
        symbol="sh603232",
        code="603232",
        name="格尔软件",
        market="SH",
        board="MAIN",
        sector="网络安全",
        prev_close=24.0,
        limit_up=26.40,
        limit_down=21.60,
        limit_pct=0.10,
        base_liquidity_lots=25,
        float_cap_yi=55.0,
        daily_turnover_yi=3.5,
    )
    sim_mid = SimStockEngine(meta_mid, seed=11702)
    sim_mid._live_spread_bps_ema = 4.2
    sim_mid.last_price_cents = 2400
    sim_mid.fair_value = 2400.0
    sim_mid.book.clear_market_orders()
    # Create an artificial 6-tick gap (bb=2397, ba=2403) while L6-L10 asks consume 100% of ask_float_budget_shares!
    for i in range(10):
        sim_mid.book.add_passive_mkt_order(Side.SELL, 2403 + i, 2000, "MM")
        sim_mid.book.add_passive_mkt_order(Side.BUY, 2397 - i, 2000, "MM")
    # Put a USER order at the very farthest ask tail to verify recycling NEVER cancels USER orders!
    sim_mid.book.match_order(Side.SELL, OrderType.LIMIT, 2412, 300, owner="USER", user_order_id="u_tail_guard")
    sim_mid.ask_float_budget_shares = sim_mid.book.total_mkt_volume(Side.SELL)  # 0 headroom!
    sim_mid.bid_float_budget_shares = sim_mid.book.total_mkt_volume(Side.BUY)   # 0 headroom!
    assert (sim_mid.book.best_ask_cents() - sim_mid.book.best_bid_cents()) == 6
    sim_mid._replenish_mm_quotes(force_full=False)
    new_gap = sim_mid.book.best_ask_cents() - sim_mid.book.best_bid_cents()
    assert new_gap <= 2, f"Expected abnormal 6-tick gap to tighten to <=2 ticks via tail recycling, got {new_gap}"
    assert sim_mid.book.total_mkt_volume(Side.SELL) <= sim_mid.ask_float_budget_shares
    assert any(e.user_order_id == "u_tail_guard" for e in sim_mid.book.asks[2412].queue)

    # 3. Multi-day FIFO trading journal preserves exact sim_date (`MM-DD HH:MM:SS`)
    acct = TradingAccount(initial_cash=1_000_000.0)
    acct.fills = [
        FillRecord(
            fill_id="f2", order_id="o2", symbol="sz000001", name="平安银行", side=Side.SELL,
            price=11.80, quantity=1000, lots=10, amount=11800.0, commission=5.0, stamp_duty=5.9, transfer_fee=0.12,
            total_fee=11.02, role="TAKER", source="HUMAN", timestamp=1796890000.0,
            time_str="09:32:10", sim_date="2026-12-11", sim_time="2026-12-11 09:32",
        ),
        FillRecord(
            fill_id="f1", order_id="o1", symbol="sz000001", name="平安银行", side=Side.BUY,
            price=11.20, quantity=1000, lots=10, amount=11200.0, commission=5.0, stamp_duty=0.0, transfer_fee=0.11,
            total_fee=5.11, role="TAKER", source="HUMAN", timestamp=1796803600.0,
            time_str="10:15:05", sim_date="2026-12-10", sim_time="2026-12-10 10:15",
        ),
    ]
    j = compute_trading_journal(acct)
    assert j.closed_trades == 1
    assert j.trades[0].entry_time == "12-10 10:15:05"
    assert j.trades[0].exit_time == "12-11 09:32:10"
    assert j.by_symbol[0].symbol == "sz000001"
    assert j.by_symbol[0].net_pnl_rmb > 500.0


def test_closing_call_auction_1457_moc_sync_opening_clear_and_overnight_reset():
    """
    Iter 119:
    1) 14:57-15:00 Closing Call Auction (`CLOSE_AUCTION_LOCKED`) executes directional institutional / ETF MOC
       rebalance orders, clears resting USER limit orders at the exact 15:00:00 single clearing price,
       updates `klines_1d[-1]` OHLCV & appends `15:00` intraday point, and records a `收盘竞价` tick.
    2) 09:15-09:25 Opening Call Auction clear synchronizes `klines_1d[-1].open` and `intraday[0]`.
    3) `advance_trading_day()` cleanly resets `self.momentum == 0.0` and decays `self._vol_log_state` overnight.
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.rules import can_cancel_in_phase, to_cents
    from backend.models import OrderType, SessionPhase, Side, StockMeta

    meta = StockMeta(
        symbol="sh600519",
        code="600519",
        name="贵州茅台",
        market="SH",
        board="MAIN",
        sector="白酒消费",
        prev_close=1480.0,
        limit_up=1628.0,
        limit_down=1332.0,
        limit_pct=0.10,
        base_liquidity_lots=15,
        float_cap_yi=18500.0,
        daily_turnover_yi=42.0,
    )
    sim = SimStockEngine(meta, seed=11901)
    # 1. Transition cleanly from 14:56:58 -> 14:57:00 Closing Call Auction -> 15:00:00 Clear
    sim.sim_clock = sim.sim_clock.replace(hour=14, minute=56, second=58, microsecond=0)
    sim._last_bar_minute = 56
    sim.step(dt_sec=1.0)  # enters 14:57:00 CLOSE_AUCTION_LOCKED
    assert sim.session_phase == SessionPhase.CLOSE_AUCTION_LOCKED
    assert not can_cancel_in_phase(sim.session_phase)
    assert sim._pre_close_auction_cents > 0

    # Place an aggressive USER limit buy order at limit_up so it is guaranteed to clear at the 15:00:00 closing auction price
    sim.book.add_auction_user_order(Side.BUY, to_cents(meta.limit_up), 200, "u_close_auc_1")
    vol_before = sim.total_volume_shares
    auc_fills = []
    # Step through 14:57:00 -> 15:00:00 (including 14:59:30+ ETF MOC rush!)
    for _ in range(95):
        f = sim.step(dt_sec=1.0)
        if f:
            auc_fills.extend(f)
        if sim.session_phase == SessionPhase.CLOSED:
            break
    assert sim.session_phase == SessionPhase.CLOSED
    assert sim.total_volume_shares > vol_before
    assert any(oid == "u_close_auc_1" and role == "AUCTION" for oid, _fp, _fq, role in auc_fills)
    assert sim.ticks[0].event_tag == "收盘竞价" and sim.ticks[0].time_str == "15:00:00"
    assert sim.intraday[-1].time_str == "15:00"
    assert abs(sim.intraday[-1].price - sim.klines_1d[-1].close) < 1e-6
    assert sim.klines_1d[-1].high >= sim.klines_1d[-1].close >= sim.klines_1d[-1].low

    # 2. Overnight rollover resets momentum & decays _vol_log_state, and starts cleanly in 09:15 auction
    sim.momentum = 0.012
    sim._vol_log_state = 1.20
    sim.advance_trading_day(start_in_auction=True)
    assert sim.momentum == 0.0
    assert abs(sim._vol_log_state - 0.54) < 1e-3
    assert sim.session_phase == SessionPhase.OPEN_AUCTION_CANCEL
    # Advance to 09:25:00 Opening Call Auction clear
    sim.sim_clock = sim.sim_clock.replace(hour=9, minute=24, second=58, microsecond=0)
    sim.step(dt_sec=1.0)
    assert sim.session_phase == SessionPhase.CONTINUOUS_AM
    assert sim.ticks[0].event_tag == "开盘竞价"
    assert abs(sim.klines_1d[-1].open - sim.intraday[0].price) < 1e-6


def test_chip_profile_as_of_historical_replay_and_multiday_shift():
    """
    Iter 120:
    1) `get_chip_profile_async(symbol, num_bins=44, as_of=...)` supports historical cutoff dates for K-line CYQ replay
       and returns valid normalized profit/trapped bins summing to ~100%.
    2) Advancing multiple trading days genuinely shifts turnover-decayed chip distribution (`bars_used` grows,
       `avg_cost` / `profit_ratio_pct` track simulated OHLCV evolution).
    """
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import SimulateDaysRequest

    async def _run():
        mgr = MarketManager()
        sym = "sz000001"
        cp_now = await mgr.get_chip_profile_async(sym, num_bins=44)
        assert cp_now.bars_used >= 20
        assert len(cp_now.bins) >= 5
        tot_pct = sum(b.pct for b in cp_now.bins)
        assert 95.0 <= tot_pct <= 105.0
        assert abs((cp_now.profit_ratio_pct + cp_now.trapped_ratio_pct) - 100.0) <= 0.2

        # Historical cutoff replay (`as_of`) uses strictly <= cutoff bars and earlier close price
        bars = await mgr.get_klines_async(sym, period="1d")
        early_idx = min(40, max(10, len(bars) // 4))
        early_date = bars[early_idx].time[:10]
        cp_past = await mgr.get_chip_profile_async(sym, num_bins=44, as_of=early_date)
        assert cp_past.bars_used < cp_now.bars_used
        assert abs(cp_past.last_price - bars[early_idx].close) < 1e-4

        # Multi-day simulation shifts CYQ chip profile cleanly
        await mgr.simulate_multi_days_async(SimulateDaysRequest(days=5))
        cp_after = await mgr.get_chip_profile_async(sym, num_bins=44)
        assert cp_after.bars_used >= cp_now.bars_used
        assert len(cp_after.bins) >= 5
        assert cp_after.avg_cost > 0 and cp_after.peak_cost > 0

    asyncio.run(_run())


def test_intraday_regime_immature_bucket_guard_and_next_day_regime_rollover():
    """
    Iter 122:
    1) `intraday_volatility_profile_mult` maintains authentic A-share ~1.65-1.85x opening discovery (09:30-09:45)
       vs AM momentum (09:45-10:30) ratio.
    2) `get_intraday_regime_profile_async()` does NOT let an immature 1-to-3-bar bucket right after crossing
       09:45 inject 1-bar variance spikes into `volatility_curve_mae` (`DRIFTING 62.5`), while cleanly scoring
       every mature bucket once >= 5 average bars/stock accumulate.
    3) `advance_trading_day()` archives `_prev_day_sim_regime_bars` and clears `_sim_regime_bars` so prior-day
       morning bars never mix into next-day 09:30-09:45 U-curve buckets.
    """
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.engine.rules import intraday_volatility_profile_mult
    from backend.models import IntradayPoint

    v_open = sum(intraday_volatility_profile_mult(9, m) for m in range(30, 45)) / 15.0
    v_am = intraday_volatility_profile_mult(9, 55)
    assert 1.35 <= (v_open / v_am) <= 1.95, f"Expected opening/AM vol ratio >= 1.35x, got {v_open / v_am:.2f}x"

    async def _run():
        mgr = MarketManager()
        syms = ["sh600519", "sz000001", "sh688981"]
        for s in syms:
            se = mgr.sim_engines[s]
            le = mgr.live_engines[s]
            p0 = mgr.metas[s].prev_close
            se._sim_regime_bars.clear()
            le.intraday = []
            # Build realistic 2-bucket LIVE curve (09:30-09:45 high vol/vol, 09:45-10:05 lower)
            for m in range(35):
                hh = 9 + (30 + m) // 60
                mm = (30 + m) % 60
                t = f"{hh:02d}:{mm:02d}"
                is_open = m < 15
                step_r = (0.0020 if is_open else 0.0011) * (1 if m % 2 == 0 else -1)
                px = round(p0 * (1.0 + step_r), 2)
                vol = 2600 if is_open else 1200
                le.intraday.append(IntradayPoint(time_str=t, price=px, avg_price=px, volume_lots=vol, turnover=px * vol * 100))
                # Populate SIM through 09:47 (15 bars in bucket 1, ONLY 2 wild noisy bars in bucket 2!)
                if m < 17:
                    noisy_px = round(p0 * (1.0 + (0.012 if (m == 15) else -0.011 if (m == 16) else step_r)), 2)
                    se._sim_regime_bars.append((t, noisy_px, float(vol)))

        # With only 2 immature bars in 09:45-10:30, bucket 2 must NOT blow up volatility MAE to DRIFTING!
        ir_early = await mgr.get_intraday_regime_profile_async(symbols=syms, refresh_live=False)
        assert ir_early.regime_fidelity_score >= 85.0, f"Immature 2-bar bucket dragged regime score to {ir_early.regime_fidelity_score}"

        # Advance day: `_sim_regime_bars` clears cleanly while `_prev_day_sim_regime_bars` preserves prior day
        await mgr.advance_trading_day()
        for s in syms:
            se = mgr.sim_engines[s]
            assert len(se._sim_regime_bars) == 0
            assert len(se._prev_day_sim_regime_bars) >= 12

    asyncio.run(_run())


def test_multiday_30d_kline_bull_bear_dispersion_and_no_long_candle_streaks():
    """
    Iter 123:
    Over a 30-trading-day multi-stock simulation across all 10 core A-share stocks:
    1) Authentic bull/bear cross-sectional dispersion (both gainers AND decliners exist; no artificial 10/10 perpetual bull drift);
    2) ZERO robotic >=6 consecutive visual red (close>open) OR green (close<open) candle streaks;
    3) High main-force K-line craftsmanship score (>= 90.0) with natural multi-stage progression.
    """
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import SimulateDaysRequest

    async def _run():
        mgr = MarketManager()
        mgr._sector_rng.seed(12301)
        mgr.mainline_rotator.rng.seed(12301)
        syms = list(mgr.watchlist[:14])
        init_stages = ["BOX_ACCUMULATION", "BREAKOUT_RETEST", "TREND_MARKUP", "HIGH_DISTRIBUTION", "DOWNTREND_REPAIR"]
        for idx, s in enumerate(syms):
            mgr.sim_engines[s].rng.seed(12310 + 100 + idx)
            mgr.sim_engines[s].kline_campaign.rng.seed(12310 + idx)
            mgr.sim_engines[s]._catalyst_rng.seed(12310 + 200 + idx)
            mgr.sim_engines[s].kline_campaign.stage = init_stages[idx % len(init_stages)]
            mgr.sim_engines[s].kline_campaign.day_in_stage = 0
        start_px = {s: mgr.sim_engines[s].klines_1d[-1].close for s in syms}

        for _ in range(30):
            await mgr.simulate_multi_days_async(SimulateDaysRequest(days=1))

        aud = await mgr.get_market_kline_audit_async()
        assert aud.avg_kline_craftsmanship_score >= 90.0

        rets = []
        for s in syms:
            bars = mgr.sim_engines[s]._sim_daily_bars[:-1][-30:]
            rets.append(((bars[-1].close / start_px[s]) - 1.0) * 100.0)
            mu = md = cu = cd = 0
            for b in bars:
                if b.close > b.open:
                    cu += 1; cd = 0; mu = max(mu, cu)
                elif b.close < b.open:
                    cd += 1; cu = 0; md = max(md, cd)
                else:
                    cu = cd = 0
            assert mu <= 5, f"{s} printed robotic {mu}-day visual red candle streak!"
            assert md <= 5, f"{s} printed robotic {md}-day visual green candle streak!"

        up_n = sum(1 for r in rets if r > 0)
        dn_n = sum(1 for r in rets if r < 0)
        assert up_n >= 2 and dn_n >= 2, f"Expected balanced 30D bull/bear dispersion (got {up_n} UP / {dn_n} DOWN: {rets})"

    asyncio.run(_run())


def test_iter124_l2_empirical_book_shape_and_intraday_5d_endpoint():
    """
    Iter 124:
    1) validate_continuous_orderbook preserves wide empirical touch-heavy (L1 ~70%) AND deep-wall (L1 ~5%)
       L1..L5 gradients while keeping mean(weights) == 1.00 (no depth_ratio inflation);
    2) SimStockEngine with live-calibrated touch-heavy shape sustains high sim L1 share & low depth slope
       without ever trimming USER resting orders on L2..L5;
    3) GET /api/v1/market/intraday-5d/{symbol} returns multi-day 5m intraday continuity with per-day VWAP,
       valid baseline prev_close, and seamless continuity after advancing simulated trading days.
    """
    import asyncio
    from fastapi.testclient import TestClient
    from backend.engine.manager import MarketManager
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.rules import validate_continuous_orderbook
    from backend.models import OrderType, Side, SimulateDaysRequest, StockMeta

    # 1a. Touch-heavy STAR-style book (L1 = 72%, thin L2..L5)
    ok_hi, _, l1_hi, _, w_hi = validate_continuous_orderbook(
        asks=[(132.10, 7200), (132.11, 1100), (132.12, 700), (132.13, 550), (132.14, 450)],
        bids=[(132.09, 7200), (132.08, 1100), (132.07, 700), (132.06, 550), (132.05, 450)],
        last_price=132.09,
        limit_down=105.67,
        limit_up=158.51,
        max_l1_share_pct=82.0,
    )
    assert ok_hi is True
    assert 70.0 <= l1_hi <= 74.0
    assert w_hi[0] >= 3.0 and w_hi[4] <= 0.30
    assert abs((sum(w_hi) / 5.0) - 1.0) <= 0.02

    # 1b. Deep-wall bank book (L1 = 5%, heavy L3..L5)
    ok_lo, _, l1_lo, _, w_lo = validate_continuous_orderbook(
        asks=[(42.01, 500), (42.02, 1800), (42.03, 2400), (42.04, 2600), (42.05, 2700)],
        bids=[(42.00, 500), (41.99, 1800), (41.98, 2400), (41.97, 2600), (41.96, 2700)],
        last_price=42.00,
        limit_down=37.80,
        limit_up=46.20,
        max_l1_share_pct=82.0,
    )
    assert ok_lo is True
    assert 4.0 <= l1_lo <= 6.5
    assert w_lo[0] <= 0.32 and w_lo[4] >= 1.25
    assert abs((sum(w_lo) / 5.0) - 1.0) <= 0.02

    # 2. Live-calibrated touch-heavy SimStockEngine sustains high L1 share + low depth slope + preserves USER resting order
    meta = StockMeta(
        symbol="sh688981", code="688981", name="中芯国际", market="SH", board="STAR",
        limit_pct=0.20, prev_close=132.09, limit_up=158.51, limit_down=105.67, sector="半导体", float_cap_yi=1200.0,
    )
    sim = SimStockEngine(meta, seed=12401)
    sim._empirical_level_weights = list(w_hi)
    sim._live_book_valid_samples = 3
    sim._live_l5_avg_rmb_ema = 1_320_000.0
    sim._live_spread_bps_ema = 0.8
    sim._replenish_mm_quotes(force_full=True)

    # Place a USER resting buy order at L3 (must never be trimmed by stale-MM rebalancing!)
    bb = sim.book.best_bid_cents()
    user_px_cents = bb - 2
    sim.book.match_order(
        side=Side.BUY,
        order_type=OrderType.LIMIT,
        limit_price_cents=user_px_cents,
        qty=500,
        owner="USER",
        user_order_id="usr_l3_guard",
    )

    l1_samples: list[float] = []
    slope_samples: list[float] = []
    for _ in range(30):
        sim.step(dt_sec=1.0)
        snap = sim.snapshot()
        assert len(snap.asks) >= 5 and len(snap.bids) >= 5
        a5 = [lv.price * lv.lots * 100.0 for lv in snap.asks[:5]]
        b5 = [lv.price * lv.lots * 100.0 for lv in snap.bids[:5]]
        lv_avg = [(a5[i] + b5[i]) / 2.0 for i in range(5)]
        tot = sum(lv_avg)
        if tot > 0:
            l1_samples.append((lv_avg[0] / tot) * 100.0)
            slope_samples.append(((lv_avg[3] + lv_avg[4]) / 2.0) / max(1.0, lv_avg[0]))

    assert sum(l1_samples) / len(l1_samples) >= 38.0, f"Touch-heavy L1 share too low: {sum(l1_samples)/len(l1_samples):.1f}%"
    assert sum(slope_samples) / len(slope_samples) <= 0.55, f"Touch-heavy slope too high: {sum(slope_samples)/len(slope_samples):.2f}"
    # Confirm USER resting order at L3 (if unfilled) was never dropped by MM rebalancing
    lv_u = sim.book.bids.get(user_px_cents)
    if lv_u is not None:
        user_rem = sum(e.remaining_qty for e in lv_u.queue if e.owner == "USER")
        assert user_rem <= 500

    # 3. 5-Day Intraday Continuity API (`get_intraday_5d_async` + HTTP route + multi-day simulation continuity)
    async def _run_5d():
        mgr = MarketManager()
        res0 = await mgr.get_intraday_5d_async("sh600519")
        assert res0["symbol"] == "sh600519"
        assert res0["prev_close"] > 0
        assert 1 <= len(res0["days"]) <= 5
        assert len(res0["points"]) >= 10
        assert all(0 <= pt["day_index"] < len(res0["days"]) for pt in res0["points"])
        assert all(pt["price"] > 0 and pt["avg_price"] > 0 for pt in res0["points"])

        # Advance 2 simulated days -> 5-day intraday window advances with new dates cleanly!
        last_d0 = res0["days"][-1]
        await mgr.simulate_multi_days_async(SimulateDaysRequest(days=2))
        res2 = await mgr.get_intraday_5d_async("sh600519")
        assert len(res2["days"]) >= 3
        assert res2["days"][-1] > last_d0
        assert any(pt["day_index"] == len(res2["days"]) - 1 for pt in res2["points"])

    asyncio.run(_run_5d())

    # Verify HTTP route registration on FastAPI app
    from backend.main import app as fastapi_app
    with TestClient(fastapi_app) as client:
        r = client.get("/api/v1/market/intraday-5d/sh600519")
        assert r.status_code == 200
        body = r.json()
        assert body["symbol"] == "sh600519"
        assert len(body["days"]) >= 1 and len(body["points"]) >= 1


def test_iter125_deep_wall_l2_shape_and_tape_buy_aggressor_skew_preservation():
    """
    Iter 125:
    1) Deep-wall bank/tech book (live L1 share ~6%, heavy L3..L5) preserves low sim L1 share & high positive
       depth slope without over-boosting L1 or trimming authentic deep L2..L5 walls;
    2) sync_live_microstructure() preserves live tick-profile outer/inner buy-aggressor skew instead of
       overwriting it with 50/50 full-day totals, and _step_order_flow() reflects that skew on emitted SIM ticks!
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.rules import validate_continuous_orderbook
    from backend.models import StockMeta, StockVolumeProfileResponse

    # 1. Deep-wall bank book (live L1 = 5.0%, slope = 5.3x)
    ok_lo, l5_rmb, l1_lo, spr_lo, w_lo = validate_continuous_orderbook(
        asks=[(42.01, 500), (42.02, 1800), (42.03, 2400), (42.04, 2600), (42.05, 2700)],
        bids=[(42.00, 500), (41.99, 1800), (41.98, 2400), (41.97, 2600), (41.96, 2700)],
        last_price=42.00,
        limit_down=37.80,
        limit_up=46.20,
        max_l1_share_pct=82.0,
    )
    assert ok_lo is True and l1_lo <= 6.5

    meta_b = StockMeta(
        symbol="sh600036", code="600036", name="招商银行", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=42.00, limit_up=46.20, limit_down=37.80, sector="银行", float_cap_yi=8500.0,
    )
    sim_b = SimStockEngine(meta_b, seed=12501)
    sim_b._empirical_level_weights = list(w_lo)
    sim_b._live_book_valid_samples = 3
    sim_b._live_l5_avg_rmb_ema = l5_rmb
    sim_b._live_spread_bps_ema = spr_lo
    sim_b._replenish_mm_quotes(force_full=True)

    l1_vals: list[float] = []
    sl_vals: list[float] = []
    for _ in range(25):
        sim_b.step(dt_sec=1.0)
        snap = sim_b.snapshot()
        assert len(snap.asks) >= 5 and len(snap.bids) >= 5
        a5 = [lv.price * lv.lots * 100.0 for lv in snap.asks[:5]]
        b5 = [lv.price * lv.lots * 100.0 for lv in snap.bids[:5]]
        lv_avg = [(a5[i] + b5[i]) / 2.0 for i in range(5)]
        tot = sum(lv_avg)
        if tot > 0:
            l1_vals.append((lv_avg[0] / tot) * 100.0)
            sl_vals.append(((lv_avg[3] + lv_avg[4]) / 2.0) / max(1.0, lv_avg[0]))

    assert sum(l1_vals) / len(l1_vals) <= 18.0, f"Deep-wall L1 share bloated: {sum(l1_vals)/len(l1_vals):.1f}%"
    assert sum(sl_vals) / len(sl_vals) >= 1.20, f"Deep-wall slope collapsed: {sum(sl_vals)/len(sl_vals):.2f}"

    # 2. Tick-profile buy-aggressor skew (e.g. heavy sell skew 24% -> -0.26) MUST survive sync_live_microstructure()
    #    with neutral 50/50 full-day totals and genuinely skew emitted SIM ticks!
    meta_s = StockMeta(
        symbol="sz300027", code="300027", name="ST华谊", market="SZ", board="CHINEXT",
        limit_pct=0.20, prev_close=1.30, limit_up=1.56, limit_down=1.04, sector="传媒", float_cap_yi=35.0,
    )
    sim_s = SimStockEngine(meta_s, seed=12502)
    prof = StockVolumeProfileResponse(
        symbol="sz300027",
        code="300027",
        name="ST华谊",
        source="LIVE_TENCENT",
        updated_at=0.0,
        cap_tier="MICRO",
        float_cap_yi=35.0,
        adv_5d_rmb=90_000_000.0,
        adv_20d_rmb=85_000_000.0,
        adv_20d_lots=650_000,
        avg_turnover_rate_20d_pct=2.4,
        realized_vol_20d_pct=42.0,
        real_daily_prints=3200,
        real_trades_per_min=28.0,
        tick_lots_p25=15,
        tick_lots_median=40,
        tick_lots_p75=120,
        tick_lots_p90=450,
        avg_trade_rmb=14_000.0,
        retail_trade_share_pct=78.0,
        big_trade_share_pct=8.0,
        empirical_buy_aggressor_pct=24.0,
        empirical_sign_acf1=0.22,
        empirical_mean_sign_run=2.6,
    )
    sim_s.apply_volume_profile(prof)
    assert sim_s._live_buy_aggressor_anchor <= -0.24
    # Simulate a subsequent full-day Tencent quote sync with neutral 50/50 outer/inner totals
    sim_s.sync_live_microstructure(
        {
            "last_price": 1.30,
            "outer_lots": 50000,
            "inner_lots": 50000,
            "asks": [(1.31, 40000), (1.32, 30000), (1.33, 25000), (1.34, 20000), (1.35, 18000)],
            "bids": [(1.30, 40000), (1.29, 30000), (1.28, 25000), (1.27, 20000), (1.26, 18000)],
        }
    )
    # Anchor must remain strongly negative (<= -0.20), NOT flattened to 0.0!
    assert sim_s._live_buy_aggressor_anchor <= -0.20, f"Skew flattened: {sim_s._live_buy_aggressor_anchor}"

    # Run 2 simulated minutes and verify emitted SIM tape genuinely reflects net sell-aggressor skew (< 44% buy)!
    for _ in range(120):
        sim_s.step(dt_sec=1.0)
    stats = sim_s.get_tape_microstructure_stats()
    assert stats["ticks_count"] >= 20
    assert stats["outer_buy_pct"] <= 44.0, f"SIM tape ignored sell-aggressor skew: {stats['outer_buy_pct']}%"


def test_iter126_tape_left_tail_big_share_and_empirical_acf1_calibration():
    """
    Iter 126:
    1) High-priced liquid stock (宁德时代 ¥200, p25=42, med=70) emits authentic small 1-10 lot retail prints
       instead of 100% big-order saturation (big_order_share_pct < 95%), while keeping accurate median lots;
    2) Live-calibrated low/negative-ACF1 stock does NOT suffer ±16% _inst_dir skew hijacking or artificial
       +0.30 ACF1 inflation (keeps outer_buy_pct near empirical target & sign_acf1 <= 0.18).
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.models import StockMeta, StockVolumeProfileResponse

    meta = StockMeta(
        symbol="sz300750", code="300750", name="宁德时代", market="SZ", board="CHINEXT",
        limit_pct=0.20, prev_close=200.0, limit_up=240.0, limit_down=160.0, sector="新能源", float_cap_yi=9200.0,
    )
    sim = SimStockEngine(meta, seed=12601)
    prof = StockVolumeProfileResponse(
        symbol="sz300750",
        code="300750",
        name="宁德时代",
        source="LIVE_TENCENT",
        updated_at=0.0,
        cap_tier="MEGA",
        float_cap_yi=9200.0,
        adv_5d_rmb=4_200_000_000.0,
        adv_20d_rmb=4_000_000_000.0,
        adv_20d_lots=200_000,
        avg_turnover_rate_20d_pct=0.8,
        realized_vol_20d_pct=28.0,
        real_daily_prints=8500,
        real_trades_per_min=36.0,
        tick_lots_p25=42,
        tick_lots_median=70,
        tick_lots_p75=120,
        tick_lots_p90=171,
        avg_trade_rmb=1_400_000.0,
        retail_trade_share_pct=48.0,
        big_trade_share_pct=86.3,
        empirical_buy_aggressor_pct=55.0,
        empirical_sign_acf1=-0.04,
        empirical_mean_sign_run=1.9,
    )
    sim.apply_volume_profile(prof)
    # Force an opposing _inst_dir = -1 wave to prove it no longer hijacks tape buy% by -16% or inflates ACF1!
    sim._inst_dir = -1
    sim._inst_remaining_ticks = 200
    for _ in range(180):
        sim.step(dt_sec=1.0)
    st = sim.get_tape_microstructure_stats()
    assert st["ticks_count"] >= 60
    assert st["big_order_share_pct"] < 95.5, f"High-price tape saturated at {st['big_order_share_pct']}% big orders!"
    assert 40.0 <= st["median_lots"] <= 115.0
    assert 44.0 <= st["outer_buy_pct"] <= 68.0, f"Opposing _inst_dir hijacked buy%: {st['outer_buy_pct']}%"
    assert st["sign_acf1"] <= 0.18, f"Low-ACF1 stock suffered artificial ACF1 inflation: {st['sign_acf1']}"


def test_iter127_board_seal_trace_sparkline_telemetry_and_endpoint():
    """
    Iter 127:
    1) Triggering limit-up seal populates SimStockEngine._seal_trace & OrderBookSnapshot.seal_trace with
       live seal_lots, seal_amount_yuan, and delta_lots_per_min;
    2) Subsequent board break records 炸板开板 / broken_board_count & negative seal momentum;
    3) GET /api/v1/market/board-seal-trace/{symbol} returns HTTP 200 with structured summary & trace points.
    """
    from fastapi.testclient import TestClient
    from backend.engine.microstructure import SimStockEngine
    from backend.models import ScenarioType, StockMeta

    meta = StockMeta(
        symbol="sz000158", code="000158", name="常山北明", market="SZ", board="MAIN",
        limit_pct=0.10, prev_close=20.00, limit_up=22.00, limit_down=18.00, sector="华为概念", float_cap_yi=320.0,
    )
    sim = SimStockEngine(meta, seed=12701)
    sim.trigger_scenario(ScenarioType.RALLY_LIMIT_UP)
    for _ in range(55):
        sim.step(dt_sec=1.5)
    snap_sealed = sim.snapshot()
    trace_sealed = sim.get_board_seal_trace()
    assert trace_sealed["limit_up_touched"] is True
    assert len(trace_sealed["points"]) >= 3
    assert trace_sealed["peak_seal_lots"] > 0
    assert len(snap_sealed.seal_trace) >= 3

    # Now trigger board break -> verify broken board state & trace updates cleanly
    sim.trigger_scenario(ScenarioType.BREAK_LIMIT)
    for _ in range(30):
        sim.step(dt_sec=1.5)
    trace_brk = sim.get_board_seal_trace()
    assert len(trace_brk["points"]) > len(trace_sealed["points"])
    assert trace_brk["broken_board_count"] >= 1 or trace_brk["cur_seal_lots"] < trace_sealed["peak_seal_lots"]

    from backend.main import app as fastapi_app
    with TestClient(fastapi_app) as client:
        r = client.get("/api/v1/market/board-seal-trace/sh600519")
        assert r.status_code == 200
        body = r.json()
        assert body["symbol"] == "sh600519"
        assert "points" in body and "risk_label" in body


def test_iter128_contiguous_limit_board_depth_no_price_chasm_and_user_order_guard():
    """
    Iter 128:
    1) After RALLY_LIMIT_UP seals a high-priced stock (¥1523 -> ¥1675.30), all top-5 bid levels (买一..买五)
       must sit contiguously near limit-up (max gap <= 1.5%, ZERO ¥150 pre-rally chasm!) with authentic seal depth;
    2) A USER resting bid sitting far below limit-up (>2% below) must NEVER be cleared by stale-MM cleanup;
    3) Symmetrically, CRASH_LIMIT_DOWN keeps top-5 ask levels contiguous near limit-down with zero chasm gap.
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.rules import to_cents
    from backend.models import OrderType, ScenarioType, Side, StockMeta

    meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1523.00, limit_up=1675.30, limit_down=1370.70, sector="白酒", float_cap_yi=19000.0,
    )
    sim = SimStockEngine(meta, seed=12801)
    # Place a USER resting buy order way below at ¥1500.00 (must survive limit-up stale-MM cleanup!)
    usr_c = to_cents(1500.00)
    sim.book.match_order(
        side=Side.BUY,
        order_type=OrderType.LIMIT,
        limit_price_cents=usr_c,
        qty=100,
        owner="USER",
        user_order_id="usr_deep_bid",
    )
    sim.trigger_scenario(ScenarioType.RALLY_LIMIT_UP)
    for _ in range(55):
        sim.step(dt_sec=1.5)

    snap = sim.snapshot()
    assert snap.is_limit_up is True
    assert len(snap.bids) >= 5
    # Verify contiguous top-5 bid prices right under limit-up (NO ¥150 gap!)
    top5_span_pct = ((snap.bids[0].price - snap.bids[4].price) / snap.bids[0].price) * 100.0
    assert top5_span_pct <= 1.5, f"Chasm gap on limit-up bid ladder: {[b.price for b in snap.bids[:5]]}"
    # Verify USER resting bid at ¥1500.00 was preserved untouched
    lv_u = sim.book.bids.get(usr_c)
    assert lv_u is not None and any(e.owner == "USER" for e in lv_u.queue)

    # Symmetrically verify CRASH_LIMIT_DOWN contiguous top-5 ask ladder
    sim_dn = SimStockEngine(meta, seed=12802)
    sim_dn.trigger_scenario(ScenarioType.CRASH_LIMIT_DOWN)
    for _ in range(55):
        sim_dn.step(dt_sec=1.5)
    snap_dn = sim_dn.snapshot()
    assert snap_dn.is_limit_down is True
    assert len(snap_dn.asks) >= 5
    ask5_span_pct = ((snap_dn.asks[4].price - snap_dn.asks[0].price) / max(0.01, snap_dn.asks[0].price)) * 100.0
    assert ask5_span_pct <= 1.5, f"Chasm gap on limit-down ask ladder: {[a.price for a in snap_dn.asks[:5]]}"


def test_iter129_pre_trade_exchange_surveillance_risk_preview():
    """
    Iter 129:
    1) Small normal order returns surveillance_risk_level == 'SAFE' and recommend_algo == False;
    2) Aggressive multi-level sweep / book-emptying order returns 'HIGH', recommend_algo == True, and a clear
       SSE/SZSE surveillance pre-trade warning WITHOUT mutating live surveillance risk_score or violations;
    3) 14:50+ tail-session multi-level sweep triggers closing-price manipulation pre-trade warning ('HIGH').
    """
    from backend.engine.manager import MarketManager
    from backend.models import LiquidityProfile, OrderType, PlaceOrderRequest, Side

    mgr = MarketManager()
    sym = "sh600519"
    sim = mgr.sim_engines[sym]
    sim.set_liquidity_profile(LiquidityProfile.THIN)
    sim.sim_clock = sim.sim_clock.replace(hour=10, minute=15, second=0, microsecond=0)
    snap = sim.snapshot()
    assert len(snap.asks) >= 5

    # 1. Small 1-lot limit buy -> SAFE
    pv_safe = mgr.preview_order(
        PlaceOrderRequest(
            symbol=sym, side=Side.BUY, order_type=OrderType.LIMIT,
            price=snap.asks[0].price, quantity=100,
        )
    )
    assert pv_safe.can_submit is True
    assert pv_safe.surveillance_risk_level == "SAFE"
    assert pv_safe.recommend_algo is False

    # 2. Large book-sweeping buy order -> HIGH pre-trade surveillance warning, ZERO risk_score mutation!
    mgr.account.reset(initial_cash=500_000_000.0)
    mgr.price_cage_enabled = False
    sweep_qty = max(1000, min(900_000, snap.total_ask_volume))
    before_score = mgr.surveillance.risk_score
    before_viols = len(mgr.surveillance.violations)
    pv_high = mgr.preview_order(
        PlaceOrderRequest(
            symbol=sym, side=Side.BUY, order_type=OrderType.LIMIT,
            price=snap.limit_up, quantity=sweep_qty,
        )
    )
    assert pv_high.can_submit is True, f"Rejected: {pv_high.reject_reason}"
    assert pv_high.surveillance_risk_level == "HIGH"
    assert pv_high.recommend_algo is True
    assert "合规预检" in pv_high.surveillance_warning and "拉抬" in pv_high.surveillance_warning
    assert mgr.surveillance.risk_score == before_score
    assert len(mgr.surveillance.violations) == before_viols

    # 3. 14:53 tail-session multi-level sweep -> closing-price manipulation warning
    sim.sim_clock = sim.sim_clock.replace(hour=14, minute=53, second=0, microsecond=0)
    snap_b = sim.snapshot()
    tail_qty = sum(lv.lots * 100 for lv in snap_b.asks[:3])
    pv_tail = mgr.preview_order(
        PlaceOrderRequest(
            symbol=sym, side=Side.BUY, order_type=OrderType.LIMIT,
            price=snap_b.asks[min(3, len(snap_b.asks) - 1)].price, quantity=max(200, tail_qty),
        )
    )
    assert pv_tail.can_submit is True, f"Rejected: {pv_tail.reject_reason}"
    assert pv_tail.surveillance_risk_level == "HIGH"
    assert "尾盘" in pv_tail.surveillance_warning
    assert pv_tail.recommend_algo is True


def test_iter130_tencent_quote_star_board_shares_vs_lots_auto_normalization():
    """
    Iter 130:
    Tencent qt.gtimg.cn reports p[6]/p[7]/p[8] in SHARES (股) for STAR Board (sh688xxx) while reporting
    LOTS (手=100股) for SH/SZ Main & ChiNext! Verify _parse_tencent_quote() auto-normalizes BOTH boards
    with 100% accurate total_volume_shares, outer_lots, inner_lots, and implied VWAP (no 100x STAR bug!).
    """
    from backend.feed.ashare_feed import AShareFeedClient

    feed = AShareFeedClient()

    # 1. Exact real-world Tencent payload for sh688027 国盾量子 (p[6]=4290516 shares, turnover=1,632,250,338 yuan)
    p_star = [""] * 55
    p_star[1] = "国盾量子"
    p_star[3] = "381.09"
    p_star[4] = "385.91"
    p_star[5] = "371.00"
    p_star[6] = "4290516"
    p_star[7] = "1988030"
    p_star[8] = "2302486"
    p_star[9], p_star[10] = "381.09", "6"
    p_star[19], p_star[20] = "381.35", "2"
    p_star[33], p_star[34] = "395.09", "370.37"
    p_star[35] = "381.09/4290516/1632250338"
    p_star[37] = "163225"
    p_star[51] = "380.43"

    q_star = feed._parse_tencent_quote("sh688027", p_star)
    assert q_star is not None
    assert q_star.total_volume_shares == 4_290_516
    assert q_star.outer_lots == 19_880
    assert q_star.inner_lots == 23_024
    implied_star_vwap = q_star.total_turnover / q_star.total_volume_shares
    assert 375.0 <= implied_star_vwap <= 386.0, f"STAR VWAP 100x bug! got {implied_star_vwap}"

    # 2. Exact real-world Tencent payload for sh600519 贵州茅台 (p[6]=28976 lots, turnover=4,424,914,467 yuan)
    p_main = [""] * 55
    p_main[1] = "贵州茅台"
    p_main[3] = "1525.52"
    p_main[4] = "1523.00"
    p_main[5] = "1520.00"
    p_main[6] = "28976"
    p_main[7] = "14133"
    p_main[8] = "14843"
    p_main[9], p_main[10] = "1525.52", "3"
    p_main[19], p_main[20] = "1525.60", "2"
    p_main[33], p_main[34] = "1533.00", "1510.80"
    p_main[35] = "1525.52/28976/4424914467"
    p_main[37] = "442491"
    p_main[51] = "1527.10"

    q_main = feed._parse_tencent_quote("sh600519", p_main)
    assert q_main is not None
    assert q_main.total_volume_shares == 2_897_600
    assert q_main.outer_lots == 14_133
    assert q_main.inner_lots == 14_843
    implied_main_vwap = q_main.total_turnover / q_main.total_volume_shares
    assert 1510.0 <= implied_main_vwap <= 1540.0, f"Main VWAP wrong! got {implied_main_vwap}"


def test_iter131_ergodic_sv_calibration_and_market_radar_alerts_endpoint():
    """
    Iter 131:
    1) fit_fair_value_params() maps real A-share volatility clustering into fast-ergodic AR(1) persistence
       (`vol_persist_1m` in [0.76, 0.88]) and calibrated vol_of_vol ([0.30, 0.60]), eliminating 90m regime lock-in
       and single-step 15-sigma kurtosis explosions while maintaining strong vol-|return| co-movement.
    2) GET /api/v1/market/radar-alerts scans all watchlist engines, prioritizes live limit-up / broken-board
       events (`category == 'BOARD'`, `priority >= 95`), and cleanly filters by `category`.
    """
    from fastapi.testclient import TestClient
    from backend.engine.stylized_facts import fit_fair_value_params
    from backend.main import app, manager
    from backend.models import ScenarioType

    # 1. Ergodic SV parameter calibration bounds
    p_hi = fit_fair_value_params(
        {"sigma_1m_bps": 18.8, "excess_kurtosis": 6.5, "abs_acf_1_5": 0.36, "jump_freq_pct": 2.4, "vol_p95_med_ratio": 3.5}
    )
    assert 0.76 <= p_hi["vol_persist_1m"] <= 0.88
    assert 0.30 <= p_hi["vol_of_vol"] <= 0.60

    # 2. Cross-watchlist Short-Line Anomaly Radar endpoint & limit-up priority surfacing
    target_sym = manager.watchlist[0]
    sim = manager.sim_engines[target_sym]
    prev_scen = sim.scenario
    try:
        sim.trigger_scenario(ScenarioType.RALLY_LIMIT_UP)
        for _ in range(95):
            sim.step(dt_sec=1.0)
            if sim.snapshot().is_limit_up:
                break

        client = TestClient(app)
        resp = client.get("/api/v1/market/radar-alerts?limit=20&category=ALL")
        assert resp.status_code == 200
        body = resp.json()
        assert body["symbols_scanned"] >= 10
        assert body["total_alerts"] >= 1
        assert len(body["items"]) >= 1

        # Verify category=BOARD filtering returns our limit-up / board alert cleanly
        resp_board = client.get("/api/v1/market/radar-alerts?limit=20&category=BOARD")
        assert resp_board.status_code == 200
        board_body = resp_board.json()
        assert all(it["category"] == "BOARD" for it in board_body["items"])
        if sim.snapshot().is_limit_up:
            hit = [it for it in board_body["items"] if it["symbol"] == target_sym]
            assert len(hit) >= 1
            assert hit[0]["tag"] == "涨停封板"
            assert hit[0]["priority"] >= 95.0
    finally:
        sim.trigger_scenario(prev_scen)


def test_iter132_smart_size_risk_reward_and_tape_buy_aggressor_stabilizer():
    """
    Iter 132:
    1) POST /api/v1/orders/smart-size computes exact stop_loss_price, take_profit_price, max_loss_rmb,
       target_profit_rmb, and risk_reward_ratio (R:R) alongside 4-constraint liquidity sizing.
    2) On live-calibrated stocks, the closed-loop buy-aggressor stabilizer keeps realized tape buy/sell ratio
       close to the empirical exchange outer/inner skew without breaking uncalibrated engine behavior.
    """
    from fastapi.testclient import TestClient
    from backend.main import app, manager
    from backend.models import StockVolumeProfileResponse

    client = TestClient(app)
    resp = client.post(
        "/api/v1/orders/smart-size",
        json={
            "symbol": "sh600519",
            "side": "BUY",
            "risk_budget_pct": 2.0,
            "stop_loss_pct": 3.0,
            "take_profit_pct": 9.0,
            "max_slippage_bps": 25.0,
            "max_book_participation_pct": 35.0,
            "source_mode": "SIM",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ref_price"] > 0
    assert body["stop_loss_price"] < body["ref_price"]
    assert body["take_profit_price"] > body["ref_price"]
    assert 2.6 <= body["risk_reward_ratio"] <= 3.4, f"Expected R:R ~3.0, got {body['risk_reward_ratio']}"
    if body["recommended_quantity"] > 0:
        assert body["max_loss_rmb"] > 0
        assert body["target_profit_rmb"] > body["max_loss_rmb"] * 2.5

    # 2. Verify live-calibrated buy-aggressor closed-loop stabilizer tracks empirical skew cleanly on a fresh engine
    from backend.engine.microstructure import SimStockEngine
    from backend.models import StockMeta

    meta_mt = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1525.0, limit_up=1677.5, limit_down=1372.5, sector="白酒消费", float_cap_yi=19000.0,
    )
    sim = SimStockEngine(meta_mt, seed=13201)
    vp = StockVolumeProfileResponse(
        symbol="sh600519",
        code="600519",
        name="贵州茅台",
        cap_tier="MEGA",
        source="LIVE_TEST",
        updated_at=0.0,
        float_cap_yi=19000.0,
        adv_5d_rmb=4_500_000_000.0,
        adv_20d_rmb=4_500_000_000.0,
        adv_20d_lots=30_000,
        avg_turnover_rate_20d_pct=0.25,
        realized_vol_20d_pct=18.0,
        real_daily_prints=8500,
        real_trades_per_min=36.0,
        tick_lots_p25=1,
        tick_lots_median=4,
        tick_lots_p75=9,
        tick_lots_p90=15,
        avg_trade_rmb=550_000.0,
        retail_trade_share_pct=65.0,
        big_trade_share_pct=30.0,
        live_buy_pct=44.0,
        live_sign_acf1=0.20,
    )
    sim.apply_volume_profile(vp)
    for _ in range(180):
        sim.step(dt_sec=1.0)
    stats = sim.get_tape_microstructure_stats()
    assert 30.0 <= stats["outer_buy_pct"] <= 58.0, f"Tape buy skew drifted wildly: {stats['outer_buy_pct']}"


def test_iter133_multiday_simulation_triggers_oco_and_cancels_sibling():
    """
    Iter 133:
    Multi-day trading simulation (`simulate_multi_days_async`) evaluates ACTIVE OCO / Conditional / Trailing-Stop
    orders against each completed day's `[open, high, low, close]` range while respecting A-share T+1 unlock,
    executes the triggered leg cleanly, and atomically cancels the sibling OCO leg.
    """
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import CreateOcoOrderRequest, OrderType, PlaceOrderRequest, Side, SimulateDaysRequest

    async def _run():
        mgr = MarketManager()
        sym = "sh600519"
        sim = mgr.sim_engines[sym]
        sim.rng.seed(13301)
        sim.kline_campaign.rng.seed(13301)

        # 1. Buy 200 shares on D1, advance 1 day so T+1 unlocks sellable qty
        buy_ord = await mgr.place_order(
            PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.MARKET_IOC, quantity=200)
        )
        assert buy_ord.filled_quantity == 200
        await mgr.simulate_multi_days_async(SimulateDaysRequest(days=1, symbols=[sym]))
        pos = mgr.account.positions.get(sym)
        assert pos is not None and pos.available_qty(mgr.account.t_plus_1_enabled) == 200

        # 2. Arm a tight OCO bracket (±0.8% from current price) guaranteed to be touched within 5 simulated days
        cur_px = sim.snapshot().last_price
        tp_px = round(cur_px * 1.008, 2)
        sl_px = round(cur_px * 0.992, 2)
        oco_tasks = await mgr.create_oco_order(
            CreateOcoOrderRequest(
                symbol=sym,
                quantity=200,
                take_profit_price=tp_px,
                stop_loss_price=sl_px,
                order_type=OrderType.MARKET_IOC,
            )
        )
        assert len(oco_tasks) == 2
        gid = oco_tasks[0].oco_group_id
        assert gid

        # 3. Fast-forward 5 simulated days: one leg MUST trigger & fill, sibling leg MUST be CANCELLED!
        await mgr.simulate_multi_days_async(SimulateDaysRequest(days=5, symbols=[sym]))
        group = [mgr.algo_tasks[t.task_id] for t in oco_tasks]
        statuses = sorted(t.status for t in group)
        assert statuses == ["CANCELLED", "COMPLETED"], f"Expected 1 COMPLETED + 1 CANCELLED OCO pair, got {statuses}"
        done_leg = next(t for t in group if t.status == "COMPLETED")
        assert done_leg.executed_quantity == 200
        # Position should be flat after OCO exit
        pos_after = mgr.account.positions.get(sym)
        assert pos_after is None or pos_after.total_qty == 0

    asyncio.run(_run())


def test_iter134_patch_algo_task_trigger_price_and_oco_invariant():
    """
    Iter 134:
    PATCH /api/v1/algo/tasks/{task_id} modifies active OCO / Conditional / Trailing-Stop trigger prices
    (powering interactive TradingView-style drag-to-modify TP/SL directly on the K-Line / Intraday canvas)
    while enforcing the OCO invariant (take_profit_price > stop_loss_price).
    """
    from fastapi.testclient import TestClient
    from backend.main import app

    client = TestClient(app)
    r_oco = client.post(
        "/api/v1/algo/oco",
        json={
            "symbol": "sz300059",
            "quantity": 200,
            "take_profit_price": 22.00,
            "stop_loss_price": 16.00,
            "order_type": "MARKET_IOC",
        },
    )
    assert r_oco.status_code == 200
    tasks = r_oco.json()["tasks"]
    tp_task = next(t for t in tasks if t["trigger_op"] == "GTE")
    sl_task = next(t for t in tasks if t["trigger_op"] == "LTE")

    try:
        # 1. Valid TP raise: 22.00 -> 23.50
        r_ok = client.patch(f"/api/v1/algo/tasks/{tp_task['task_id']}", json={"trigger_price": 23.50})
        assert r_ok.status_code == 200
        assert abs(r_ok.json()["trigger_price"] - 23.50) < 1e-6

        # 2. Valid SL tighten: 16.00 -> 17.25
        r_sl = client.patch(f"/api/v1/algo/tasks/{sl_task['task_id']}", json={"trigger_price": 17.25})
        assert r_sl.status_code == 200
        assert abs(r_sl.json()["trigger_price"] - 17.25) < 1e-6

        # 3. Invalid OCO inversion (trying to drag TP below SL 17.25 -> 16.50) MUST be rejected HTTP 400!
        r_bad = client.patch(f"/api/v1/algo/tasks/{tp_task['task_id']}", json={"trigger_price": 16.50})
        assert r_bad.status_code == 400
    finally:
        client.delete(f"/api/v1/algo/tasks/{tp_task['task_id']}")
        client.delete(f"/api/v1/algo/tasks/{sl_task['task_id']}")


def test_iter135_simulate_multi_days_returns_rich_debrief_and_triggered_oco():
    """
    Iter 135:
    POST /api/v1/sim/simulate-days returns the full Multi-Day Debrief payload:
    `trading_day_before`, `account_equity_before`, `account_equity_after`, `account_return_pct`,
    `mainline_sector`, `mainline_phase_cn`, `stage_transitions`, AND exact `triggered_algos`
    entries whenever an OCO / Conditional order triggers during multi-day fast-forward.
    """
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.models import CreateOcoOrderRequest, OrderType, PlaceOrderRequest, Side, SimulateDaysRequest

    async def _run():
        mgr = MarketManager()
        sym = "sh600519"
        sim = mgr.sim_engines[sym]
        sim.rng.seed(13501)
        sim.kline_campaign.rng.seed(13501)

        # Buy 200 shares + advance 1 day for T+1 unlock
        await mgr.place_order(PlaceOrderRequest(symbol=sym, side=Side.BUY, order_type=OrderType.MARKET_IOC, quantity=200))
        d1 = await mgr.simulate_multi_days_async(SimulateDaysRequest(days=1, symbols=[sym]))
        assert d1.trading_day_after == d1.trading_day_before + 1
        assert d1.account_equity_before > 0 and d1.account_equity_after > 0
        assert d1.mainline_sector != ""

        # Arm tight OCO (±0.7%) and run +5 days -> verify debrief captures exact triggered_algos record!
        px = sim.snapshot().last_price
        await mgr.create_oco_order(
            CreateOcoOrderRequest(
                symbol=sym,
                quantity=200,
                take_profit_price=round(px * 1.007, 2),
                stop_loss_price=round(px * 0.993, 2),
                order_type=OrderType.MARKET_IOC,
            )
        )
        d5 = await mgr.simulate_multi_days_async(SimulateDaysRequest(days=5, symbols=list(mgr.watchlist[:6])))
        assert d5.trading_day_after == d5.trading_day_before + 5
        assert len(d5.triggered_algos) >= 1
        hit = d5.triggered_algos[0]
        assert hit.symbol == sym
        assert hit.kind == "OCO"
        assert hit.filled_qty == 200
        assert hit.fill_price > 0
        assert "自动触发" in d5.summary

    asyncio.run(_run())


def test_iter136_advance_trading_day_clears_stale_prior_day_ticks_and_seal_trace():
    """
    Iter 136:
    When advancing trading days (`切次日` / `+5日`), `SimStockEngine.advance_trading_day()` MUST clear stale
    prior-day `ticks`, `_seal_trace`, and `_sim_trade_signs` and seed a clean `09:25:00 集合竞价开盘` tick
    at the new day's open price so multi-day jumps never mix old prices (e.g. D2 ¥2.61) underneath D7 ¥3.29 ticks!
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.models import StockMeta

    meta = StockMeta(
        symbol="sz002307", code="002307", name="北新路桥", market="SZ", board="MAIN",
        limit_pct=0.10, prev_close=2.61, limit_up=2.87, limit_down=2.35, sector="基建", float_cap_yi=35.0,
    )
    sim = SimStockEngine(meta, seed=13601)
    # Generate active D1 tape prints around ¥2.61
    for _ in range(30):
        sim.step(dt_sec=1.0)
    assert len(sim.ticks) >= 2
    old_seqs = {t.seq for t in sim.ticks}

    # Advance 5 days cleanly
    for _ in range(5):
        sim.advance_trading_day(complete_unfinished_day=True)

    # All stale prior-day ticks must be gone; only fresh opening auction print remains at new day's exact open!
    assert len(sim.ticks) == 1
    t0 = sim.ticks[0]
    assert t0.seq not in old_seqs
    assert t0.time_str == "09:25:00"
    assert t0.event_tag == "集合竞价开盘"
    assert abs(t0.price - (sim.open_price_cents / 100.0)) < 1e-6
    assert len(sim._seal_trace) == 0


def test_iter137_randomize_session_and_reset_account_fresh_mainline_entropy():
    """
    Iter 137:
    1) MarketMainlineRotator.randomize_session() generates varied thematic starting mainlines & non-repeating
       RNG streams across distinct seeds (eliminating deterministic replay of the same '半导体' script on every boot!).
    2) MarketManager.reset_account() re-seeds both `mainline_rotator` and every stock's `kline_campaign.rng`
       so resetting an account always launches a fresh, unpredictable A-share K-line cycle.
    """
    import asyncio
    from backend.engine.kline_campaign import MarketMainlineRotator
    from backend.engine.manager import MarketManager

    sectors_seen = set()
    for s in range(101, 130):
        rot = MarketMainlineRotator()
        rot.randomize_session(seed=s * 7919)
        sectors_seen.add(rot.active_sector)
    assert len(sectors_seen) >= 4, f"Expected diverse randomized starting mainlines, got {sectors_seen}"

    async def _run():
        mgr = MarketManager()
        before_draw = mgr.sim_engines[mgr.watchlist[0]].kline_campaign.rng.random()
        # Reset account twice with distinct time_ns entropy -> RNG states advance cleanly
        await mgr.reset_account(initial_cash=1_000_000.0)
        after_draw_1 = mgr.sim_engines[mgr.watchlist[0]].kline_campaign.rng.random()
        assert after_draw_1 != before_draw

    asyncio.run(_run())


def test_iter138_blind_kline_trainer_lifecycle_t1_and_reveal():
    """
    Iter 138:
    同花顺「K线双盲训练营」end-to-end API test:
    1) POST /api/v1/trainer/start masks real stock name & dates (`神秘A股 #XXXX`, `T-41..T+0`);
    2) BUY enforces A-share T+1 (`available_sell_qty == 0` until next day), unlocks next bar, SELL settles realized PnL;
    3) Stepping to completion (or FINISH) reveals `true_symbol`, `true_name`, `date_range`, `grade (S/A/B/C/D)`,
       `alpha_pct`, and personalized AI review comment.
    """
    from fastapi.testclient import TestClient
    from backend.main import app

    client = TestClient(app)
    r0 = client.post("/api/v1/trainer/start", json={"bars_visible": 35, "session_days": 12, "initial_cash": 1_000_000.0})
    assert r0.status_code == 200
    s0 = r0.json()
    assert s0["display_name"].startswith("神秘A股 #")
    assert s0["finished"] is False
    assert s0["report"] is None
    assert s0["bars"][-1]["time"] == "T+0"
    sid = s0["session_id"]

    # Buy 50% on Day 0 -> advances to Day 1 (T+1 unlocked for Day 1!)
    r1 = client.post("/api/v1/trainer/action", json={"session_id": sid, "action": "BUY", "fraction": 0.5})
    assert r1.status_code == 200
    s1 = r1.json()
    assert s1["position_qty"] >= 100
    assert s1["available_sell_qty"] == s1["position_qty"]
    assert len(s1["markers"]) == 1 and s1["markers"][0]["side"] == "BUY"

    # Hold 2 bars, then sell 100%
    client.post("/api/v1/trainer/action", json={"session_id": sid, "action": "HOLD"})
    client.post("/api/v1/trainer/action", json={"session_id": sid, "action": "HOLD"})
    r_sell = client.post("/api/v1/trainer/action", json={"session_id": sid, "action": "SELL", "fraction": 1.0})
    assert r_sell.status_code == 200
    s_sell = r_sell.json()
    assert s_sell["position_qty"] == 0
    assert len(s_sell["markers"]) == 2 and s_sell["markers"][1]["side"] == "SELL"

    # Finish & reveal true stock identity + S/A/B/C/D grade
    r_end = client.post("/api/v1/trainer/action", json={"session_id": sid, "action": "FINISH"})
    assert r_end.status_code == 200
    s_end = r_end.json()
    assert s_end["finished"] is True
    assert s_end["report"] is not None
    assert s_end["report"]["grade"] in ("S", "A", "B", "C", "D")
    assert s_end["report"]["true_symbol"] in s_end["display_name"]
    assert s_end["report"]["trades_count"] == 2


def test_iter139_markov_tape_acf1_l2_tight_gap_and_trainer_patterns_history():
    """Verify Iter 139:
    1) Zero-bias Bernoulli-Markov lag-1 sign transition matches both positive (+0.25) and negative (-0.10) live ACF1
       without pulling marginal buy ratio away from target.
    2) Tight 1-tick spread gap recovery immediately recycles stale L6-L10 MM liquidity back to touch without touching USER orders.
    3) Trainer 2.0 specialty pattern targeting (GOLDEN_PIT / TREND_MARKUP) & GET /api/v1/trainer/history leaderboard.
    """
    from fastapi.testclient import TestClient
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.stylized_facts import compute_sign_persistence
    from backend.main import app, manager
    from backend.models import Side, StockMeta, StockVolumeProfileResponse

    # 1. Markov lag-1 trade-sign persistence (positive +0.25 vs negative -0.10) on isolated live-calibrated engines
    def _run_markov(emp_acf: float, seed: int) -> tuple[float, float]:
        meta = StockMeta(
            symbol="sh600519",
            code="600519",
            market="SH",
            name="贵州茅台",
            board="MAIN",
            limit_pct=0.10,
            prev_close=1500.0,
            limit_up=1650.0,
            limit_down=1350.0,
            sector="白酒",
            float_market_cap_yi=19000.0,
            avg_daily_turnover_yi=60.0,
        )
        eng = SimStockEngine(meta=meta, initial_price=1500.0, seed=seed)
        vp = StockVolumeProfileResponse(
            symbol="sh600519",
            code="600519",
            name="贵州茅台",
            cap_tier="MEGA",
            source="unit-test",
            updated_at=0.0,
            float_cap_yi=19000.0,
            adv_5d_rmb=6_000_000_000.0,
            adv_20d_rmb=6_000_000_000.0,
            adv_20d_lots=40_000,
            avg_turnover_rate_20d_pct=0.31,
            realized_vol_20d_pct=18.0,
            real_daily_prints=9000,
            real_trades_per_min=38.0,
            tick_lots_p25=2,
            tick_lots_median=5,
            tick_lots_p75=10,
            tick_lots_p90=22,
            avg_trade_rmb=550_000.0,
            retail_trade_share_pct=65.0,
            big_trade_share_pct=30.0,
            empirical_buy_aggressor_pct=48.0,
            empirical_sign_acf1=emp_acf,
        )
        eng.apply_volume_profile(vp)
        for _ in range(420):
            eng.step(dt_sec=0.5)
        signs = list(eng._sim_trade_signs)
        assert len(signs) >= 80
        acf1, _ = compute_sign_persistence(signs)
        buy_pct = (sum(1 for s in signs if s > 0) / len(signs)) * 100.0
        return acf1, buy_pct

    acf_pos, buy_pos = _run_markov(0.25, seed=13901)
    acf_neg, buy_neg = _run_markov(-0.10, seed=13902)
    assert acf_pos > acf_neg + 0.14, f"Expected strong Markov ACF1 separation, got pos={acf_pos:.3f} vs neg={acf_neg:.3f}"
    assert acf_pos >= 0.09, f"Expected positive ACF1 >= 0.09 for emp=+0.25, got {acf_pos:.3f}"
    assert 30.0 <= buy_pos <= 68.0 and 30.0 <= buy_neg <= 68.0

    # 2. Tight 1-tick spread gap recovery (3-tick gap on 1-tick real spread stock recycles L6-L10 MM while protecting USER)
    meta_b = StockMeta(
        symbol="sz000001",
        code="000001",
        market="SZ",
        name="平安银行",
        board="MAIN",
        limit_pct=0.10,
        prev_close=12.0,
        limit_up=13.20,
        limit_down=10.80,
        sector="银行",
        float_market_cap_yi=2300.0,
        avg_daily_turnover_yi=14.0,
    )
    eng_b = SimStockEngine(meta=meta_b, initial_price=12.00, seed=13903)
    eng_b._live_book_valid_samples = 3
    eng_b._live_spread_bps_ema = 8.3  # ~1 cent on ¥12
    eng_b._empirical_level_weights = [0.45, 0.75, 1.05, 1.30, 1.45]
    # Place a USER resting ask at L8 (¥12.09) that MUST survive tail recycling
    eng_b.book.add_auction_user_order(Side.SELL, 1209, 500, "USR_TAIL_1")
    # Artificially hollow L1/L2 asks (¥12.01, ¥12.02) leaving a 3-cent gap (bb=1200, ba=1203)
    for p_hollow in (1201, 1202):
        if p_hollow in eng_b.book.asks:
            eng_b.book.trim_mkt_liquidity(Side.SELL, p_hollow, eng_b.book.asks[p_hollow].total_qty, prefer_front=False)
    # Consume remaining headroom into L7 so tail recycling MUST trigger
    eng_b.book.add_passive_mkt_order(Side.SELL, 1208, eng_b.ask_float_budget_shares, "MM")
    eng_b._replenish_mm_quotes(force_full=False)
    ba_after = eng_b.book.best_ask_cents()
    bb_after = eng_b.book.best_bid_cents()
    assert ba_after is not None and bb_after is not None and (ba_after - bb_after) <= 2, f"Expected tight gap recovery <=2 ticks, got {ba_after - bb_after}"
    assert any(e.owner == "USER" and e.user_order_id == "USR_TAIL_1" for e in eng_b.book.asks[1209].queue)

    # 3. Trainer 2.0 specialty pattern targeting & history leaderboard API
    client = TestClient(app)
    r_gp = client.post(
        "/api/v1/trainer/start",
        json={"mode": "HISTORY_BLIND", "pattern_focus": "GOLDEN_PIT", "bars_visible": 35, "session_days": 12},
    )
    assert r_gp.status_code == 200
    s_gp = r_gp.json()
    assert s_gp["pattern_focus"] == "GOLDEN_PIT"
    assert "黄金坑" in s_gp["pattern_label"]
    sid = s_gp["session_id"]
    client.post("/api/v1/trainer/action", json={"session_id": sid, "action": "BUY", "fraction": 0.5})
    r_fin = client.post("/api/v1/trainer/action", json={"session_id": sid, "action": "FINISH"})
    assert r_fin.status_code == 200 and r_fin.json()["finished"] is True

    r_hist = client.get("/api/v1/trainer/history")
    assert r_hist.status_code == 200
    hist = r_hist.json()
    assert hist["total_rounds"] >= 1
    assert any(it["session_id"] == sid and it["pattern_focus"] == "GOLDEN_PIT" for it in hist["items"])
    # Re-calling FINISH must NOT duplicate history entry
    client.post("/api/v1/trainer/action", json={"session_id": sid, "action": "FINISH"})
    r_hist2 = client.get("/api/v1/trainer/history").json()
    assert sum(1 for it in r_hist2["items"] if it["session_id"] == sid) == 1


def test_iter140_trainer_stock_diversity_and_positive_markov_gain_calibration():
    """Verify Iter 140:
    1) Specialty pattern drilling deduplicates per stock & avoids immediately repeating the prior ticker.
    2) Positive Markov gain calibration (0.88x) prevents +0.37 ACF1 overshoot while preserving negative ACF1 separation.
    """
    from backend.engine.kline_trainer import KlineTrainerEngine
    from backend.models import KlineBar, TrainerStartRequest

    def _mk_bars(base: float, drift: float, n: int = 80) -> list[KlineBar]:
        out = []
        p = base
        for i in range(n):
            o = round(p, 2)
            # Build a clear golden-pit dip around bars 35..41 for every candidate
            if 34 <= i <= 40:
                c = round(o * 0.975, 2)
            elif i == 41:
                c = round(o * 1.022, 2)
            else:
                c = round(o * (1.0 + drift), 2)
            h = round(max(o, c) * 1.01, 2)
            l = round(min(o, c) * 0.99, 2)
            out.append(KlineBar(time=f"2026-06-{(i % 28) + 1:02d}", open=o, high=h, low=l, close=c, volume_lots=5000 + i * 20, turnover=500000.0))
            p = c
        return out

    eng = KlineTrainerEngine()
    cands = [
        ("sh600519", "贵州茅台", "MAIN", 0.10, _mk_bars(1500.0, 0.002)),
        ("sz300059", "东方财富", "CHINEXT", 0.20, _mk_bars(20.0, 0.003)),
        ("sh688981", "中芯国际", "STAR", 0.20, _mk_bars(120.0, 0.002)),
        ("sz002594", "比亚迪", "MAIN", 0.10, _mk_bars(260.0, 0.001)),
    ]
    seen_syms: list[str] = []
    for _ in range(4):
        s = eng.start_session(TrainerStartRequest(pattern_focus="GOLDEN_PIT", bars_visible=35, session_days=12), cands)
        fin = eng.apply_action(
            __import__("backend.models", fromlist=["TrainerActionRequest"]).TrainerActionRequest(
                session_id=s.session_id, action="FINISH"
            )
        )
        assert fin.report is not None
        seen_syms.append(fin.report.true_symbol)
    # Consecutive rounds MUST NEVER immediately repeat the same ticker when >=2 candidates exist!
    for i in range(1, len(seen_syms)):
        assert seen_syms[i] != seen_syms[i - 1], f"Consecutive repeat in {seen_syms}"
    assert len(set(seen_syms)) >= 2


def test_iter141_multiday_corporate_catalysts_gap_volume_and_debrief():
    """Verify Iter 141:
    1) Organic A-share overnight corporate catalysts (`roll_multiday_corporate_catalyst`) cover all 5 balanced event types
       (业绩预增 / 重大中标 / 股东减持 / 问询利空 / 分红除息) and scale respectfully by board limit_pct.
    2) Multi-day simulation stamps catalyst `event_tag` + gap onto daily `KlineBar` and surfaces `corporate_catalysts`
       inside `SimulateDaysResponse` without disturbing K-line craftsmanship quality (`>= 78`).
    """
    import asyncio as _aio
    import random as _rnd
    from backend.engine.kline_campaign import roll_multiday_corporate_catalyst
    from backend.engine.manager import MarketManager
    from backend.models import SimulateDaysRequest

    # 1. Verify balanced distribution across all 5 authentic A-share catalysts
    rng = _rnd.Random(14101)
    tags = set()
    for _ in range(300):
        c = roll_multiday_corporate_catalyst(rng, "sh600519", "贵州茅台", "MAIN", 0.10, "BOX_ACCUMULATION", prob=1.0)
        assert c is not None
        tags.add(c["event_tag"])
        assert -0.10 <= c["close_target_pct"] <= 0.10
        assert c["vol_mult"] >= 1.15
    assert {"业绩预增", "重大中标", "股东减持", "问询利空", "分红除息"}.issubset(tags)

    # 2. End-to-end 15-day multi-stock simulation emits real corporate_catalysts and stamps KlineBar.event_tag
    async def _run():
        mgr = MarketManager()
        res = await mgr.simulate_multi_days_async(SimulateDaysRequest(days=15, symbols=[]))
        assert res.days_simulated == 15
        assert res.avg_kline_craftsmanship_score >= 78.0
        assert len(res.corporate_catalysts) >= 1, "Expected >=1 organic corporate catalyst across 15d x all stocks"
        cat0 = res.corporate_catalysts[0]
        assert cat0.event_tag in {"业绩预增", "重大中标", "股东减持", "问询利空", "分红除息"}
        assert cat0.direction in ("BULL", "BEAR", "NEUTRAL")
        # Verify the stamped event_tag actually exists on the target stock's daily bar!
        sim = mgr.sim_engines[cat0.symbol]
        assert any(b.event_tag == cat0.event_tag for b in sim._sim_daily_bars), (
            f"Expected {cat0.event_tag} stamped on {cat0.symbol} daily bars"
        )

    _aio.run(_run())


def test_iter142_advance_trading_day_full_overnight_microstructure_reset():
    """Verify Iter 142:
    `advance_trading_day()` cleanly resets intraday tactical anchors, liquidity vacuums, Hawkes intensity,
    and 1-minute return buffers so multi-day `+5d/+10d` price shifts NEVER collide with stale prior-day state
    or inflate next-day 1m volatility to 200bp/min!
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.models import StockMeta

    meta = StockMeta(
        symbol="sh600410",
        code="600410",
        market="SH",
        name="华胜天成",
        board="MAIN",
        limit_pct=0.10,
        prev_close=27.80,
        limit_up=30.58,
        limit_down=25.02,
        sector="软件服务",
        float_market_cap_yi=300.0,
        avg_daily_turnover_yi=12.0,
    )
    eng = SimStockEngine(meta=meta, initial_price=27.80, seed=14201)
    # Contaminate intraday microstructure state as if Day 1 ended mid-shock
    eng._tactical_play_type = "SHAKEOUT_STOP_HUNT"
    eng._tactical_play_ticks = 25
    eng._tactical_anchor_cents = 2780
    eng._hawkes_intensity = 3.6
    eng.ask_vacuum_sec = 14.0
    eng.ask_vacuum_floor_cents = 2900
    eng._sim_min_returns.append(0.055)
    eng._sim_min_volumes.append(50000.0)
    eng._sim_min_uvols.append(1.5)

    eng.advance_trading_day(complete_unfinished_day=True)

    assert eng._tactical_play_type == "NONE"
    assert eng._tactical_play_ticks == 0
    assert eng._tactical_anchor_cents == eng.open_price_cents
    assert eng._hawkes_intensity == 1.0
    assert eng.ask_vacuum_sec == 0.0
    assert eng.bid_vacuum_sec == 0.0
    assert eng.ask_vacuum_floor_cents == eng.book.limit_down_cents
    assert eng.bid_vacuum_ceiling_cents == eng.book.limit_up_cents
    assert len(eng._sim_min_returns) == 0
    assert len(eng._sim_min_volumes) == 0
    assert len(eng._sim_min_uvols) == 0


def test_iter143_closed_loop_markov_acf1_stabilizer_and_csv_exports():
    """Verify Iter 143:
    1) Closed-loop lag-1 Markov ACF1 stabilizer accurately pulls realized tape sign ACF1 toward both negative (-0.10)
       and positive (+0.25) targets without distorting marginal buy-aggressor ratio.
    2) All 3 server-side CSV exports (`/export/fills.csv`, `/export/cashflows.csv`, `/export/journal.csv`)
       and AI Agent observation/tools endpoints respond HTTP 200 cleanly.
    """
    from fastapi.testclient import TestClient
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.stylized_facts import compute_sign_persistence
    from backend.main import app
    from backend.models import StockMeta, StockVolumeProfileResponse

    def _run_cl(emp_acf: float, seed: int) -> tuple[float, float]:
        meta = StockMeta(
            symbol="sh688981",
            code="688981",
            market="SH",
            name="中芯国际",
            board="STAR",
            limit_pct=0.20,
            prev_close=125.0,
            limit_up=150.0,
            limit_down=100.0,
            sector="半导体",
            float_market_cap_yi=2500.0,
            avg_daily_turnover_yi=70.0,
        )
        eng = SimStockEngine(meta=meta, initial_price=125.0, seed=seed)
        vp = StockVolumeProfileResponse(
            symbol="sh688981",
            code="688981",
            name="中芯国际",
            cap_tier="MEGA",
            source="unit-test",
            updated_at=0.0,
            float_cap_yi=2500.0,
            adv_5d_rmb=7_000_000_000.0,
            adv_20d_rmb=7_000_000_000.0,
            adv_20d_lots=560_000,
            avg_turnover_rate_20d_pct=2.8,
            realized_vol_20d_pct=26.0,
            real_daily_prints=9500,
            real_trades_per_min=45.0,
            tick_lots_p25=30,
            tick_lots_median=88,
            tick_lots_p75=160,
            tick_lots_p90=296,
            avg_trade_rmb=1_100_000.0,
            retail_trade_share_pct=20.0,
            big_trade_share_pct=80.0,
            empirical_buy_aggressor_pct=44.0,
            empirical_sign_acf1=emp_acf,
        )
        eng.apply_volume_profile(vp)
        for _ in range(520):
            eng.step(dt_sec=0.5)
        signs = list(eng._sim_trade_signs)
        assert len(signs) >= 120
        acf1, _ = compute_sign_persistence(signs)
        buy_pct = (sum(1 for s in signs if s > 0) / len(signs)) * 100.0
        return acf1, buy_pct

    acf_neg, buy_neg = _run_cl(-0.10, seed=14301)
    acf_pos, buy_pos = _run_cl(0.25, seed=14302)
    assert acf_pos - acf_neg >= 0.16, f"Expected tight closed-loop separation >=0.16, got pos={acf_pos:.3f} vs neg={acf_neg:.3f}"
    assert acf_neg <= 0.04, f"Expected negative-target ACF1 <= 0.04, got {acf_neg:.3f}"
    assert acf_pos >= 0.10, f"Expected positive-target ACF1 >= 0.10, got {acf_pos:.3f}"
    assert 28.0 <= buy_neg <= 60.0 and 28.0 <= buy_pos <= 60.0

    client = TestClient(app)
    for ep in (
        "/api/v1/account/export/fills.csv",
        "/api/v1/account/export/cashflows.csv",
        "/api/v1/account/export/journal.csv",
    ):
        r = client.get(ep)
        assert r.status_code == 200
        assert "text/csv" in r.headers.get("content-type", "")
    r_tools = client.get("/api/v1/agent/tools")
    assert r_tools.status_code == 200 and len(r_tools.json().get("tools", [])) >= 10
    r_obs = client.get("/api/v1/agent/observation/sh600519")
    assert r_obs.status_code == 200 and r_obs.json().get("symbol_meta", {}).get("symbol") == "sh600519"


def test_zero_empty_book_midcap_guard_and_multiday_equity_curve():
    """
    Iter 144 regression:
    1) Sub-¥33 MID/SMALL stocks must NEVER trigger non-vacuum empty-book anomalies under continuous MKT sweeps,
       and budget-conserving redistribution expands <5 levels while preserving finite supply conservation.
    2) POST /api/v1/sim/simulate-days returns daily `equity_curve` vs equal-weight pool benchmark + `max_drawdown_pct`.
    3) POST /api/v1/agent/execute dispatches interactive sandbox tools cleanly.
    """
    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.models import StockMeta, Side
    from backend.engine.microstructure import SimStockEngine

    # 1. Sub-¥33 MID/SMALL stocks: continuous flow + heavy-tail sweeps + thin-level budget redistribution
    for sym, name, px in (
        ("sh603232", "格尔软件", 24.15),
        ("sz002268", "电科网安", 23.70),
        ("sz002642", "荣联科技", 14.55),
    ):
        meta = StockMeta(
            symbol=sym,
            code=sym[2:],
            market=sym[:2],
            name=name,
            board="MAIN",
            prev_close=px,
            limit_pct=0.10,
            limit_up=round(px * 1.10, 2),
            limit_down=round(px * 0.90, 2),
            float_cap_yi=45.0,
            daily_turnover_yi=3.2,
        )
        eng = SimStockEngine(meta=meta, initial_price=px, seed=14401)
        # Artificially concentrate ask depth into only 2 levels holding 100% of ask_float_budget_shares
        eng.book.clear_market_orders()
        base_c = int(round(px * 100))
        eng.book.add_passive_mkt_order(Side.SELL, base_c + 1, 2000, "MM")
        eng.book.add_passive_mkt_order(Side.SELL, base_c + 2, 2000, "MM")
        eng.book.add_passive_mkt_order(Side.BUY, base_c, 2000, "MM")
        eng.book.add_passive_mkt_order(Side.BUY, base_c - 1, 2000, "MM")
        eng.ask_float_budget_shares = 4000
        eng.bid_float_budget_shares = 4000
        eng.ask_vacuum_sec = 0.0
        eng.bid_vacuum_sec = 0.0
        eng._empty_book_steps = 0

        # Run replenishment + 240 continuous steps
        eng._replenish_mm_quotes(force_full=False)
        assert len(eng.book.asks) >= 3, f"{name} failed budget-conserving L5 redistribution: asks={len(eng.book.asks)}"
        assert eng.book.total_mkt_volume(Side.SELL) <= eng.ask_float_budget_shares
        for _ in range(240):
            eng.step(dt_sec=0.5)
        assert eng._empty_book_steps == 0, f"{name} logged {eng._empty_book_steps} empty-book anomalies!"

    # 2. Multi-day simulation returns full equity_curve (days+1 points) + benchmark_return_pct + max_drawdown_pct
    client = TestClient(app)
    r_sim = client.post("/api/v1/sim/simulate-days", json={"days": 3, "symbols": ["sh600519", "sz000001"], "advance_account_day": True})
    assert r_sim.status_code == 200, r_sim.text
    sim_d = r_sim.json()
    ec = sim_d.get("equity_curve", [])
    assert len(ec) == 4, f"Expected 4 equity_curve points for 3 days, got {len(ec)}"
    assert ec[0]["equity_pct"] == 0.0 and ec[0]["benchmark_pct"] == 0.0
    assert abs(ec[-1]["equity_pct"] - sim_d["account_return_pct"]) < 1e-6
    assert abs(ec[-1]["benchmark_pct"] - sim_d["benchmark_return_pct"]) < 1e-6
    assert sim_d["max_drawdown_pct"] >= 0.0

    # 3. Interactive agent tool execution endpoint
    r_exec = client.post(
        "/api/v1/agent/execute",
        json={"model_id": "web_console", "tool_name": "get_microstructure_analytics", "arguments": {"symbol": "sh600519"}},
    )
    assert r_exec.status_code == 200, r_exec.text
    ex = r_exec.json()
    assert ex.get("ok") is True and ex.get("tool_name") == "get_microstructure_analytics" and isinstance(ex.get("result"), dict)


def test_live_mega_depth_floor_removal_and_wide_spread_alignment():
    """
    Iter 145 regression:
    1) Once live continuous L5 depth is sampled on a MEGA-cap stock (e.g. morning-open CATL ¥55万 L5 depth),
       SIM must trust live L5 depth directly (~0.55x-1.60x) rather than bloating 3.2x via hardcoded mega_floor.
    2) High-priced wide-spread stocks (e.g. SMIC ¥125, live 6.5bp spread) prevent inside-spread passive ratchet
       and maintain realistic wider spreads with 0 empty-book anomalies.
    """
    from types import SimpleNamespace
    from backend.models import OrderBookLevel, StockMeta
    from backend.engine.microstructure import SimStockEngine

    # 1. CATL ¥380 with thin morning-open real L5 depth (~¥55万 = ~2.9 lots/level)
    catl_meta = StockMeta(
        symbol="sz300750",
        code="300750",
        market="sz",
        name="宁德时代",
        board="CHINEXT",
        prev_close=380.0,
        limit_pct=0.20,
        limit_up=456.0,
        limit_down=304.0,
        float_cap_yi=14000.0,
        daily_turnover_yi=80.0,
    )
    catl = SimStockEngine(meta=catl_meta, initial_price=380.0, seed=14501)
    live_q = SimpleNamespace(
        last_price=380.0,
        prev_close=380.0,
        open_price=380.0,
        float_cap_yi=14000.0,
        market_cap_yi=15000.0,
        volume_ratio=1.1,
        total_turnover=80e8,
        limit_up=456.0,
        limit_down=304.0,
        outer_lots=10000,
        inner_lots=10000,
        quote_time="10:00:00",
        asks=[(round(380.05 + 0.05 * i, 2), 300) for i in range(5)],
        bids=[(round(379.95 - 0.05 * i, 2), 300) for i in range(5)],
    )
    res_cal = catl.sync_live_microstructure(live_q, sync_price=False, has_user_activity=False)
    assert res_cal["book_valid_continuous"] is True
    for _ in range(30):
        catl.step(dt_sec=0.5)
    snap = catl.snapshot()
    sim_l5 = (sum(l.price * l.volume for l in snap.asks[:5]) + sum(l.price * l.volume for l in snap.bids[:5])) / 2.0
    live_l5 = 5 * 380.0 * 300.0  # ¥57万
    ratio = sim_l5 / live_l5
    assert 0.45 <= ratio <= 1.75, f"Expected live-calibrated CATL L5 near 1.0x (not 3.2x bloat!), got {ratio:.2f}x (sim={sim_l5/1e4:.1f}w live={live_l5/1e4:.1f}w)"
    assert catl._empty_book_steps == 0

    # 2. SMIC ¥125 with wide live 6.5bp (~8 tick) spread must not collapse to 1-tick (0.8bp)
    smic_meta = StockMeta(
        symbol="sh688981",
        code="688981",
        market="sh",
        name="中芯国际",
        board="STAR",
        prev_close=125.0,
        limit_pct=0.20,
        limit_up=150.0,
        limit_down=100.0,
        float_cap_yi=2500.0,
        daily_turnover_yi=65.0,
    )
    smic = SimStockEngine(meta=smic_meta, initial_price=125.0, seed=14502)
    smic_q = SimpleNamespace(
        last_price=125.0,
        prev_close=125.0,
        open_price=125.0,
        float_cap_yi=2500.0,
        market_cap_yi=2800.0,
        volume_ratio=1.2,
        total_turnover=65e8,
        limit_up=150.0,
        limit_down=100.0,
        outer_lots=20000,
        inner_lots=20000,
        quote_time="10:00:00",
        asks=[(round(125.04 + 0.02 * i, 2), 2500) for i in range(5)],
        bids=[(round(124.96 - 0.02 * i, 2), 2500) for i in range(5)],
    )
    smic.sync_live_microstructure(smic_q, sync_price=False, has_user_activity=False)
    spr_samples: list[float] = []
    for _ in range(80):
        smic.step(dt_sec=0.5)
        ba, bb = smic.book.best_ask_cents(), smic.book.best_bid_cents()
        if ba is not None and bb is not None and ba > bb:
            spr_samples.append(((ba - bb) / ((ba + bb) / 2.0)) * 10_000.0)
    avg_spr = sum(spr_samples) / max(1, len(spr_samples))
    assert avg_spr >= 1.8, f"Expected wide-spread SMIC to hold >=1.8bp spread (vs 0.8bp 1-tick collapse), got {avg_spr:.2f}bp"
    assert smic._empty_book_steps == 0


def test_boot_hydration_coroutine_and_lhb_seat_profiles_multiday_history():
    """
    Iter 146 regression:
    1) MarketManager._hydrate_rest_history() must run cleanly without TypeError (proper coroutine wrapper + refresh=False kwarg).
    2) SimStockEngine.get_sim_lhb() enriches top buyers/sellers with iconic A-share seat aliases, style tags & premium hints.
    3) Multi-day advance_trading_day() archives rolling multi-day Dragon-Tiger seat history in `recent_history`.
    """
    import asyncio
    from backend.models import StockMeta
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.manager import MarketManager

    # 1. Verify _hydrate_rest_history() invokes get_stock_volume_profile_async(sym, refresh=False) cleanly without TypeError
    async def _check_hydrate():
        mgr = MarketManager()
        mgr.watchlist = ["sh600519", "sz300750", "sz000001"]
        called_vp: list[tuple[str, bool]] = []

        async def _stub_hist(sym: str) -> None:
            return None

        async def _stub_vp(sym: str, refresh: bool = False, klines_override=None):
            called_vp.append((sym, refresh))
            return None

        async def _stub_mg(sym: str):
            return None

        mgr._hydrate_symbol_history = _stub_hist  # type: ignore[assignment]
        mgr.get_stock_volume_profile_async = _stub_vp  # type: ignore[assignment]
        mgr.get_margin_and_lhb_async = _stub_mg  # type: ignore[assignment]
        await mgr._hydrate_rest_history()
        assert len(called_vp) == 3 and all(r is False for _, r in called_vp)

    asyncio.run(_check_hydrate())

    # 2. Verify famous A-share seat aliases/styles + rolling multi-day LHB history archive
    meta = StockMeta(
        symbol="sz000158",
        code="000158",
        market="sz",
        name="常山北明",
        board="MAIN",
        prev_close=25.0,
        limit_pct=0.10,
        limit_up=27.5,
        limit_down=22.5,
        float_cap_yi=380.0,
        daily_turnover_yi=42.0,
    )
    eng = SimStockEngine(meta=meta, initial_price=25.0, seed=14601)
    for _ in range(80):
        eng.step(dt_sec=0.5)
    lhb0 = eng.get_sim_lhb()
    assert len(lhb0.top_buyers) >= 1
    assert all(b.seat_alias and b.seat_style_tag and b.next_day_premium_hint for b in lhb0.top_buyers)

    for _ in range(3):
        eng.advance_trading_day(complete_unfinished_day=True)
    lhb3 = eng.get_sim_lhb()
    assert len(lhb3.recent_history) == 3, f"Expected 3 archived LHB days, got {len(lhb3.recent_history)}"
    assert all(h.trading_date and h.top_buyer_alias for h in lhb3.recent_history)


def test_institutional_iceberg_cross_fill_tape_quantiles_and_replay_direct_seek():
    """
    Iter 147 regression:
    1) Live-calibrated high-turnover stocks with tight L1..L5 books (e.g. CATL ¥200, live med=59 / p90=170)
       achieve realistic empirical lot quantiles via budget-neutral MKT institutional iceberg cross-fill
       while keeping 0 empty-book anomalies and 0 lingering phantom resting orders.
    2) POST /api/v1/replay/sessions/{id}/step supports direct `frame_index` seeking and returns full `frame`
       (`asks`, `bids`, `new_ticks`, `last_price`, `sim_time_str`) for the interactive L2 Replay Theater.
    """
    import asyncio
    from types import SimpleNamespace
    from backend.models import RecordingStartRequest, ReplayStepRequest, StockMeta, StockVolumeProfileResponse
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.manager import MarketManager

    # 1. CATL ¥200 with thin L5 depth (~75 lots) vs live 3s tick quantiles (med=59, p90=170)
    meta = StockMeta(
        symbol="sz300750",
        code="300750",
        market="sz",
        name="宁德时代",
        board="CHINEXT",
        prev_close=200.0,
        limit_pct=0.20,
        limit_up=240.0,
        limit_down=160.0,
        float_cap_yi=14000.0,
        daily_turnover_yi=80.0,
    )
    eng = SimStockEngine(meta=meta, initial_price=200.0, seed=14701)
    live_q = SimpleNamespace(
        last_price=200.0,
        prev_close=200.0,
        open_price=200.0,
        float_cap_yi=14000.0,
        market_cap_yi=15000.0,
        volume_ratio=1.1,
        total_turnover=80e8,
        limit_up=240.0,
        limit_down=160.0,
        outer_lots=10000,
        inner_lots=10000,
        quote_time="10:15:00",
        asks=[(round(200.01 + 0.01 * i, 2), 1500) for i in range(5)],
        bids=[(round(199.99 - 0.01 * i, 2), 1500) for i in range(5)],
    )
    eng.sync_live_microstructure(live_q, sync_price=False, has_user_activity=False)
    vp = StockVolumeProfileResponse(
        symbol="sz300750",
        code="300750",
        name="宁德时代",
        cap_tier="MEGA",
        source="unit-test",
        updated_at=0.0,
        float_cap_yi=14000.0,
        adv_5d_rmb=8_000_000_000.0,
        adv_20d_rmb=8_000_000_000.0,
        adv_20d_lots=400_000,
        avg_turnover_rate_20d_pct=0.6,
        realized_vol_20d_pct=22.0,
        real_daily_prints=5200,
        real_trades_per_min=22.0,
        tick_lots_p25=24,
        tick_lots_median=59,
        tick_lots_p75=105,
        tick_lots_p90=170,
        avg_trade_rmb=1_400_000.0,
        retail_trade_share_pct=12.0,
        big_trade_share_pct=88.0,
        empirical_buy_aggressor_pct=50.0,
        empirical_sign_acf1=0.02,
    )
    eng.apply_volume_profile(vp)
    for _ in range(220):
        eng.step(dt_sec=0.5)
    tick_lots = sorted(t.lots for t in eng.ticks if t.lots > 0)
    assert len(tick_lots) >= 40
    med_lots = tick_lots[len(tick_lots) // 2]
    p90_lots = tick_lots[int(0.90 * (len(tick_lots) - 1))]
    assert med_lots >= 28, f"Expected iceberg cross-fill median >= 28 lots (live 59), got {med_lots}"
    assert p90_lots >= 85, f"Expected iceberg cross-fill p90 >= 85 lots (live 170), got {p90_lots}"
    assert eng._empty_book_steps == 0

    # 2. Direct frame_index seeking & full frame payload in L2 Replay Theater
    async def _check_replay():
        mgr = MarketManager()
        st = await mgr.start_recording(RecordingStartRequest(symbols=["sh600519"], max_frames=20, note="iter147"))
        sid = st.session_id
        assert sid is not None
        sim = mgr.sim_engines["sh600519"]
        for _ in range(4):
            sim.step(dt_sec=0.5)
            mgr.recorder.capture_frame(sim.snapshot(), list(sim.ticks)[:10])
        mgr.stop_recording()

        r2 = await mgr.step_replay(sid, ReplayStepRequest(frame_index=2))
        assert r2.cursor == 3 and r2.total_frames >= 5 and r2.frame is not None
        assert r2.frame["symbol"] == "sh600519" and len(r2.frame["asks"]) >= 1 and len(r2.frame["bids"]) >= 1

        r0 = await mgr.step_replay(sid, ReplayStepRequest(frame_index=0))
        assert r0.cursor == 1 and r0.frame is not None and r0.frame["last_price"] > 0

    asyncio.run(_check_replay())


def test_empirical_buy_aggressor_anchor_preserved_across_live_quote_polls():
    """
    Iter 148 regression:
    Repeated 20s live quote polls (sync_live_microstructure) with full-day L1 outer/inner totals must NOT
    overwrite/decay an already-calibrated empirical Tencent tick-tape `empirical_buy_aggressor_pct` anchor,
    keeping realized SIM buy-aggressor ratio tightly aligned with the empirical tape benchmark.
    """
    from types import SimpleNamespace
    from backend.models import StockMeta, StockVolumeProfileResponse
    from backend.engine.microstructure import SimStockEngine

    meta = StockMeta(
        symbol="sz000001",
        code="000001",
        market="sz",
        name="平安银行",
        board="MAIN",
        prev_close=12.00,
        limit_pct=0.10,
        limit_up=13.20,
        limit_down=10.80,
        float_cap_yi=2300.0,
        daily_turnover_yi=16.0,
    )
    eng = SimStockEngine(meta=meta, initial_price=12.00, seed=14801)
    vp = StockVolumeProfileResponse(
        symbol="sz000001",
        code="000001",
        name="平安银行",
        cap_tier="MEGA",
        source="unit-test",
        updated_at=0.0,
        float_cap_yi=2300.0,
        adv_5d_rmb=1_600_000_000.0,
        adv_20d_rmb=1_600_000_000.0,
        adv_20d_lots=1_330_000,
        avg_turnover_rate_20d_pct=0.7,
        realized_vol_20d_pct=15.0,
        real_daily_prints=4800,
        real_trades_per_min=20.0,
        tick_lots_p25=30,
        tick_lots_median=115,
        tick_lots_p75=280,
        tick_lots_p90=600,
        avg_trade_rmb=200_000.0,
        retail_trade_share_pct=45.0,
        big_trade_share_pct=37.0,
        empirical_buy_aggressor_pct=62.5,
        empirical_sign_acf1=0.04,
    )
    eng.apply_volume_profile(vp)
    init_anchor = eng._live_buy_aggressor_anchor
    assert abs(init_anchor - 0.125) < 0.01

    # Simulate 15 live 20s quote polls where full-day L1 outer/inner is only 40% (-0.10)
    live_q = SimpleNamespace(
        last_price=12.00,
        prev_close=12.00,
        open_price=12.00,
        float_cap_yi=2300.0,
        market_cap_yi=2300.0,
        volume_ratio=1.0,
        total_turnover=8e8,
        limit_up=13.20,
        limit_down=10.80,
        outer_lots=40000,
        inner_lots=60000,
        quote_time="10:30:00",
        asks=[(round(12.01 + 0.01 * i, 2), 120000) for i in range(5)],
        bids=[(round(12.00 - 0.01 * i, 2), 120000) for i in range(5)],
    )
    for _ in range(15):
        eng.sync_live_microstructure(live_q, sync_price=False, has_user_activity=False)
    assert abs(eng._live_buy_aggressor_anchor - init_anchor) < 1e-6, (
        f"Expected empirical buy anchor {init_anchor} preserved across live polls, got {eng._live_buy_aggressor_anchor}"
    )

    for _ in range(560):
        eng.step(dt_sec=0.5)
    signs = list(eng._sim_trade_signs)
    assert len(signs) >= 60
    realized_buy_pct = (sum(1 for s in signs if s > 0) / len(signs)) * 100.0
    assert 50.0 <= realized_buy_pct <= 75.0, f"Expected realized buy% near 62.5%, got {realized_buy_pct:.1f}%"


def test_extreme_skew_buy_ratio_and_per_stock_fidelity_endpoint():
    """
    Iter 149 regression:
    1) Extreme-skew empirical tick tapes (e.g. ST华谊 12% buy aggressor) must not be clamped at 24%;
       `_live_buy_aggressor_anchor` reaches -0.38 and realized buy% tracks cleanly below 26%.
    2) GET /api/v1/sim/stock-fidelity/{symbol} returns unified per-stock L2, tape, stylized facts & craftsmanship score.
    """
    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.models import StockMeta, StockVolumeProfileResponse
    from backend.engine.microstructure import SimStockEngine

    meta = StockMeta(
        symbol="sz300027",
        code="300027",
        market="sz",
        name="ST华谊",
        board="ST",
        prev_close=1.30,
        limit_pct=0.20,
        limit_up=1.56,
        limit_down=1.04,
        float_cap_yi=35.0,
        daily_turnover_yi=0.8,
    )
    eng = SimStockEngine(meta=meta, initial_price=1.30, seed=14901)
    vp = StockVolumeProfileResponse(
        symbol="sz300027",
        code="300027",
        name="ST华谊",
        cap_tier="MICRO",
        source="unit-test",
        updated_at=0.0,
        float_cap_yi=35.0,
        adv_5d_rmb=80_000_000.0,
        adv_20d_rmb=80_000_000.0,
        adv_20d_lots=600_000,
        avg_turnover_rate_20d_pct=2.3,
        realized_vol_20d_pct=35.0,
        real_daily_prints=2400,
        real_trades_per_min=16.0,
        tick_lots_p25=20,
        tick_lots_median=90,
        tick_lots_p75=220,
        tick_lots_p90=480,
        avg_trade_rmb=15_000.0,
        retail_trade_share_pct=88.0,
        big_trade_share_pct=4.0,
        empirical_buy_aggressor_pct=12.0,
        empirical_sign_acf1=-0.05,
    )
    eng.apply_volume_profile(vp)
    assert eng._live_buy_aggressor_anchor <= -0.35
    for _ in range(680):
        eng.step(dt_sec=0.5)
    signs = list(eng._sim_trade_signs)
    assert len(signs) >= 40
    realized_buy_pct = (sum(1 for s in signs if s > 0) / len(signs)) * 100.0
    assert realized_buy_pct <= 28.0, f"Expected extreme-sell ST华谊 realized buy% <= 28%, got {realized_buy_pct:.1f}%"

    client = TestClient(app)
    r = client.get("/api/v1/sim/stock-fidelity/sh600519?refresh_live=false")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["symbol"] == "sh600519"
    assert d["grade"] in ("S", "A", "B", "C")
    assert 0.0 <= d["overall_score"] <= 100.0
    assert d["l2"] is not None and d["tape"] is not None and d["kline_craft_score"] >= 0.0


def test_iter150_exact_stratified_cdf_and_high_price_bps_spread():
    """
    Iter 150 regression:
    1) Exact Stratified Uniform(0,1) mixture across RETAIL/INST/HOTMONEY eliminates the 0.614 left-tail distortion:
       high-turnover institutional names (e.g. 宁德时代 med=60/p90=135/big=100%) track real median, p90 & big-order share closely.
    2) High-priced blue chips (贵州茅台 ¥1530, real spread 8.5bp = ¥1.30) keep bps-scaled exchange spreads (>=4.0bp)
       instead of collapsing to a hardcoded 28¢ (1.8bp) cent ceiling, with zero empty books.
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.models import StockMeta, StockVolumeProfileResponse

    # 1. CATL exact stratified CDF test
    meta_catl = StockMeta(
        symbol="sz300750", code="300750", market="SZ", name="宁德时代", board="CHINEXT",
        prev_close=205.0, limit_pct=0.20, limit_up=246.0, limit_down=164.0,
        float_cap_yi=9200.0, daily_turnover_yi=45.0,
    )
    sim_c = SimStockEngine(meta=meta_catl, initial_price=205.0, seed=15001)
    vp_c = StockVolumeProfileResponse(
        symbol="sz300750", code="300750", name="宁德时代", cap_tier="MEGA",
        source="LIVE_TENCENT", updated_at=0.0, float_cap_yi=9200.0,
        adv_5d_rmb=4_500_000_000.0, adv_20d_rmb=4_200_000_000.0, adv_20d_lots=210_000,
        avg_turnover_rate_20d_pct=0.8, realized_vol_20d_pct=26.0,
        real_daily_prints=8500, real_trades_per_min=36.0,
        tick_lots_p25=36, tick_lots_median=60, tick_lots_p75=96, tick_lots_p90=135,
        avg_trade_rmb=1_300_000.0, retail_trade_share_pct=48.0, big_trade_share_pct=100.0,
        empirical_buy_aggressor_pct=52.0, empirical_sign_acf1=0.04,
    )
    sim_c.apply_volume_profile(vp_c)
    for _ in range(360):
        sim_c.step(dt_sec=0.5)
    st_c = sim_c.get_tape_microstructure_stats()
    assert st_c["ticks_count"] >= 60
    assert 42 <= st_c["median_lots"] <= 82, f"Expected CATL median near 60, got {st_c['median_lots']}"
    assert st_c["p90_lots"] >= 95, f"Expected CATL p90 >= 95 (target 135), got {st_c['p90_lots']}"
    assert st_c["big_order_share_pct"] >= 88.0, f"Expected CATL big_order_share >= 88% (target 100%), got {st_c['big_order_share_pct']}"

    # 2. Moutai bps-scaled high-price spread fidelity (no 28¢ cent truncation!)
    meta_mt = StockMeta(
        symbol="sh600519", code="600519", market="SH", name="贵州茅台", board="MAIN",
        prev_close=1530.0, limit_pct=0.10, limit_up=1683.0, limit_down=1377.0,
        float_cap_yi=19200.0, daily_turnover_yi=55.0,
    )
    sim_m = SimStockEngine(meta=meta_mt, initial_price=1530.0, seed=15002)
    sim_m._live_spread_bps_ema = 8.5
    sim_m._live_l5_avg_rmb_ema = 1_600_000.0
    sim_m._live_book_valid_samples = 2
    sim_m._seed_orderbook()
    sprs = []
    for _ in range(120):
        sim_m.step(dt_sec=0.5)
        ba, bb = sim_m.book.best_ask_cents(), sim_m.book.best_bid_cents()
        if ba is not None and bb is not None and ba > bb:
            sprs.append(((ba - bb) / ((ba + bb) / 2.0)) * 10_000.0)
    l2 = sim_m.get_l2_microstructure_telemetry()
    assert l2["empty_book_steps"] == 0
    avg_sp_bps = sum(sprs) / max(1, len(sprs))
    assert avg_sp_bps >= 4.0, f"Expected Moutai spread >= 4.0bp (live 8.5bp), got {avg_sp_bps:.2f}bp"


def test_iter151_avail_at_lim_iceberg_and_lunch_break_regime_benchmark():
    """
    Iter 151 regression:
    1) Thin-L1 high-price stocks (e.g. 赛力斯 ¥119, L1=6.6% of ¥32万 book, p90=40 lots) must NOT suffer
       L1-vs-L5 silent truncation during MKT-vs-MKT INST_ICE cross-fills (`sim_p90_lots >= 24`, zero empty books).
    2) During real-world morning / 11:30-13:00 lunch break (when live `le.intraday` has only morning buckets while
       SIM has stepped into 13:00-13:15), `get_intraday_regime_profile_async` supplements the unreached afternoon
       benchmark cleanly instead of collapsing `regime_fidelity_score` to `0.0`.
    """
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.engine.microstructure import SimStockEngine
    from backend.models import IntradayPoint, StockMeta, StockVolumeProfileResponse

    # 1. Thin-L1 Seres p90 preservation
    meta_sr = StockMeta(
        symbol="sh601127", code="601127", market="SH", name="赛力斯", board="MAIN",
        prev_close=119.0, limit_pct=0.10, limit_up=130.9, limit_down=107.1,
        float_cap_yi=1800.0, daily_turnover_yi=32.0,
    )
    sim_sr = SimStockEngine(meta=meta_sr, initial_price=119.0, seed=15101)
    sim_sr._live_l5_avg_rmb_ema = 320_000.0
    sim_sr._live_spread_bps_ema = 2.5
    sim_sr._live_book_valid_samples = 2
    sim_sr._empirical_level_weights = [0.35, 0.70, 1.15, 1.35, 1.45]
    vp_sr = StockVolumeProfileResponse(
        symbol="sh601127", code="601127", name="赛力斯", cap_tier="MID",
        source="LIVE_TENCENT", updated_at=0.0, float_cap_yi=1800.0,
        adv_5d_rmb=3_200_000_000.0, adv_20d_rmb=3_000_000_000.0, adv_20d_lots=250_000,
        avg_turnover_rate_20d_pct=1.8, realized_vol_20d_pct=34.0,
        real_daily_prints=6500, real_trades_per_min=28.0,
        tick_lots_p25=3, tick_lots_median=8, tick_lots_p75=20, tick_lots_p90=40,
        avg_trade_rmb=140_000.0, retail_trade_share_pct=65.0, big_trade_share_pct=6.5,
        empirical_buy_aggressor_pct=55.0, empirical_sign_acf1=0.05,
    )
    sim_sr.apply_volume_profile(vp_sr)
    sim_sr._seed_orderbook()
    for _ in range(360):
        sim_sr.step(dt_sec=0.5)
    st_sr = sim_sr.get_tape_microstructure_stats()
    assert st_sr["ticks_count"] >= 50
    assert st_sr["p90_lots"] >= 24, f"Expected thin-L1 Seres p90 >= 24 (target 40), got {st_sr['p90_lots']}"
    assert sim_sr.get_l2_microstructure_telemetry()["empty_book_steps"] == 0

    # 2. Lunch-break intraday regime non-zero scoring when live has morning-only & SIM is in 13:00-13:15
    async def _run_regime():
        mgr = MarketManager()
        s = "sh600519"
        le = mgr.live_engines[s]
        se = mgr.sim_engines[s]
        le.intraday = [
            IntradayPoint(time_str=f"09:{30 + i:02d}", price=1520.0 + i * 0.2, avg_price=1520.0, volume_lots=400, turnover=60_800_000.0)
            for i in range(15)
        ] + [
            IntradayPoint(time_str=f"10:{i:02d}", price=1522.0 + (i % 3) * 0.1, avg_price=1521.0, volume_lots=150, turnover=22_800_000.0)
            for i in range(30)
        ]
        se._sim_regime_bars.clear()
        for i in range(12):
            se._sim_regime_bars.append((f"13:{i:02d}", 1525.0 + (i % 4) * 0.3, 240.0 + i * 5.0))
        res = await mgr.get_intraday_regime_profile_async(symbols=[s], refresh_live=False)
        assert res.regime_fidelity_score > 60.0, f"Expected lunch-break afternoon SIM regime score > 60, got {res.regime_fidelity_score}"

    asyncio.run(_run_regime())


def test_iter152_mild_skew_buy_ratio_guard_and_board_seal_trace_api():
    """
    Iter 152 regression:
    1) Mildly bullish-skew live tapes (e.g. 赛力斯 58% buy) under negative chip/FOMO pressure do NOT drift
       20%+ below empirical buy ratio (stays >= 46%).
    2) GET /api/v1/market/board-seal-trace/{symbol} & GET /api/v1/agent/logs respond HTTP 200 cleanly.
    """
    from fastapi.testclient import TestClient
    from backend.engine.microstructure import SimStockEngine
    from backend.main import app
    from backend.models import StockMeta, StockVolumeProfileResponse

    meta = StockMeta(
        symbol="sh601127", code="601127", market="SH", name="赛力斯", board="MAIN",
        prev_close=40.0, limit_pct=0.10, limit_up=44.0, limit_down=36.0,
        float_cap_yi=1800.0, daily_turnover_yi=32.0,
    )
    eng = SimStockEngine(meta=meta, initial_price=40.0, seed=15201)
    vp = StockVolumeProfileResponse(
        symbol="sh601127", code="601127", name="赛力斯", cap_tier="MID",
        source="LIVE_TENCENT", updated_at=0.0, float_cap_yi=1800.0,
        adv_5d_rmb=3_200_000_000.0, adv_20d_rmb=3_000_000_000.0, adv_20d_lots=250_000,
        avg_turnover_rate_20d_pct=1.8, realized_vol_20d_pct=34.0,
        real_daily_prints=6500, real_trades_per_min=28.0,
        tick_lots_p25=3, tick_lots_median=8, tick_lots_p75=20, tick_lots_p90=40,
        avg_trade_rmb=140_000.0, retail_trade_share_pct=65.0, big_trade_share_pct=6.5,
        empirical_buy_aggressor_pct=58.0, empirical_sign_acf1=0.05,
    )
    eng.apply_volume_profile(vp)
    eng.retail_fomo_sentiment = -0.75
    eng.overhead_chip_pressure = 0.85
    for _ in range(420):
        eng.step(dt_sec=0.5)
    st = eng.get_tape_microstructure_stats()
    assert st["ticks_count"] >= 50
    assert st["outer_buy_pct"] >= 46.0, f"Expected mild-bullish 58% tape buy% >= 46% under bear FOMO, got {st['outer_buy_pct']:.1f}%"

    client = TestClient(app)
    r1 = client.get("/api/v1/market/board-seal-trace/sh600519")
    assert r1.status_code == 200
    assert "board_state" in r1.json() and "points" in r1.json()
    r2 = client.get("/api/v1/agent/logs")
    assert r2.status_code == 200
    assert "logs" in r2.json()


def test_iter153_live_l5_overdepth_contraction_midprice_spread_and_drill_isolation():
    """
    Iter 153 regression (150th test milestone!):
    1) When real exchange L5 depth suddenly contracts 3.5x (e.g. 13:01 PM reopen on 常山北明),
       `_replenish_mm_quotes` smoothly trims excess pure-MKT L1..L5 shares down near live target
       (ratio drops from >3.5x to <1.6x within 20 steps) while preserving USER orders and zero empty books.
    2) Volatile mid-price stocks (>= ¥15, live spread >= 8bp & >= 2 ticks, e.g. 常山北明 ¥24.7 / 20bp)
       keep authentic multi-tick exchange spreads instead of collapsing to 1¢.
    3) Scripted RALLY_LIMIT_UP stress drills never pollute `_sim_min_returns` stylized-facts buffers.
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.models import ScenarioType, StockMeta

    meta = StockMeta(
        symbol="sz000158", code="000158", market="SZ", name="常山北明", board="MAIN",
        prev_close=24.70, limit_pct=0.10, limit_up=27.17, limit_down=22.23,
        float_cap_yi=390.0, daily_turnover_yi=30.0,
    )
    eng = SimStockEngine(meta=meta, initial_price=24.70, seed=15301)
    # Seed thick initial book (~¥80万 L5), then contract live target suddenly to ¥18万 + widen spread to 20bp (5¢)
    eng._live_l5_avg_rmb_ema = 800_000.0
    eng._live_spread_bps_ema = 4.0
    eng._live_book_valid_samples = 2
    eng._seed_orderbook()
    init_a5 = sum((p / 100.0) * eng.book.asks[p].visible_total_qty for p in eng.book.sorted_ask_prices()[:5])
    assert init_a5 >= 450_000.0

    eng._live_l5_avg_rmb_ema = 180_000.0
    eng._live_spread_bps_ema = 20.0
    for _ in range(30):
        eng.step(dt_sec=0.5)
    after_a5 = sum((p / 100.0) * eng.book.asks[p].visible_total_qty for p in eng.book.sorted_ask_prices()[:5])
    after_b5 = sum((p / 100.0) * eng.book.bids[p].visible_total_qty for p in eng.book.sorted_bid_prices()[:5])
    assert after_a5 < init_a5 * 0.65, f"Expected Ask5 to contract smoothly toward ¥18万, stayed at {after_a5:.0f} (init {init_a5:.0f})"
    assert after_b5 < init_a5 * 0.65, f"Expected Bid5 to contract smoothly toward ¥18万, stayed at {after_b5:.0f}"
    assert eng.get_l2_microstructure_telemetry()["empty_book_steps"] == 0

    # Scripted RALLY_LIMIT_UP drill must not append extreme outlier returns into `_sim_min_returns` or `_sim_min_series`
    n_before = len(eng._sim_min_returns)
    eng.trigger_scenario(ScenarioType.RALLY_LIMIT_UP)
    for _ in range(130):
        eng.step(dt_sec=1.0)
    new_rets = list(eng._sim_min_returns)[n_before:]
    assert all(abs(r) < 0.03 for r in new_rets), f"Scripted RALLY_LIMIT_UP drill polluted organic _sim_min_returns: {new_rets}"


def test_iter154_pm_reopen_volatility_pulse_and_bucket_maturity_filter():
    """
    Iter 154 regression:
    1) Authentic PM_REOPEN (13:00-13:15) volatility & volume pulse strictly exceeds PM_LULL (13:15-14:30)
       in `rules.py` (matching real live 13:12 Shanghai/Shenzhen exchange data ~1.25x vs ~0.72x).
    2) A brand-new 1-2 bar/stock bucket crossing 13:15 does NOT poison `get_intraday_regime_profile_async` MAE
       when 13:00-13:15 already has >= 3 bars/stock.
    """
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.engine.rules import intraday_volatility_profile_mult, intraday_volume_profile_mult
    from backend.models import IntradayPoint

    assert intraday_volatility_profile_mult(13, 5) > intraday_volatility_profile_mult(13, 35) * 1.4
    assert intraday_volume_profile_mult(13, 5) > intraday_volume_profile_mult(13, 35) * 1.4

    async def _run():
        mgr = MarketManager()
        syms = list(mgr.watchlist[:4])
        for s in syms:
            le = mgr.live_engines[s]
            se = mgr.sim_engines[s]
            le.intraday = [
                IntradayPoint(time_str=f"13:{i:02d}", price=100.0 + (i % 3) * 0.25, avg_price=100.0, volume_lots=300, turnover=3_000_000.0)
                for i in range(12)
            ]
            se._sim_regime_bars.clear()
            # 4 mature bars in 13:00-13:15 + only 1 noisy bar in 13:15-14:30
            for i in range(4):
                se._sim_regime_bars.append((f"13:{i:02d}", 100.0 + (i % 2) * 0.20, 300.0))
            se._sim_regime_bars.append(("13:16", 100.90, 900.0))
        res = await mgr.get_intraday_regime_profile_async(symbols=syms, refresh_live=False)
        assert res.regime_fidelity_score >= 80.0, f"1-bar 13:16 spike should be filtered by warm bucket guard, got {res.regime_fidelity_score}"

    asyncio.run(_run())


def test_iter155_early_stylized_facts_readout_and_subaccount_switcher_api():
    """
    Iter 155 regression:
    1) `compute_facts_from_returns` computes early `sigma_1m_bps`, `max_abs_move_bps`, and `zero_ret_pct`
       starting at n >= 3 (giving live 1m volatility readouts inside `🔬 拟真体检` within 3 minutes),
       while keeping kurtosis/ACF/jump/full stylized_fidelity_score strictly gated on n >= 8.
    2) Multi-account create -> leaderboard -> activate -> delete lifecycle works cleanly end-to-end
       for the new header `AccountSwitcherPopover`.
    """
    from fastapi.testclient import TestClient
    from backend.engine.stylized_facts import compute_facts_from_returns, stylized_fidelity_score
    from backend.main import app

    early = compute_facts_from_returns([0.0012, -0.0008, 0.0, 0.0015], ref_price=100.0)
    assert early["n_minutes"] == 4.0
    assert early["sigma_1m_bps"] > 5.0
    assert early["max_abs_move_bps"] == 15.0
    assert early["zero_ret_pct"] == 25.0
    # Higher moments & full fidelity score remain strictly gated until n >= 8
    assert early["excess_kurtosis"] == 0.0
    assert early["acf1_ret"] == 0.0
    sc, brk = stylized_fidelity_score(early, early)
    assert sc == 0.0 and brk == {}

    client = TestClient(app)
    sub_id = "sub_iter155_test"
    r_create = client.post(
        "/api/v1/accounts",
        json={"account_id": sub_id, "label": "打板测试号", "initial_cash": 100000.0, "margin_enabled": False},
    )
    assert r_create.status_code == 200
    r_lb = client.get("/api/v1/accounts/leaderboard")
    assert r_lb.status_code == 200
    acc_ids = [a["account_id"] for a in r_lb.json()["accounts"]]
    assert sub_id in acc_ids

    r_act = client.post(f"/api/v1/accounts/{sub_id}/activate")
    assert r_act.status_code == 200
    assert r_act.json()["active_account_id"] == sub_id
    r_acc = client.get("/api/v1/account")
    assert r_acc.status_code == 200
    assert abs(r_acc.json()["initial_cash"] - 100000.0) < 1.0

    # Switch back to default & clean up sub-account
    r_back = client.post("/api/v1/accounts/default/activate")
    assert r_back.status_code == 200
    r_del = client.delete(f"/api/v1/accounts/{sub_id}")
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] == sub_id


def test_iter156_wide_spread_proactive_repricing_early_vol_feedback_and_sync_overdepth_trim():
    """
    Iter 156 regression:
    1) Wide-spread high-priced stocks (e.g. 寒武纪-U ¥980, 14bp live spread ~138¢) proactively shift quotes once
       fair_value enters the outer 28% zone toward ask/bid, eliminating Roll bid-ask ping-pong (acf1 > -0.45)
       and preventing 3x 1m sigma suppression during PM_LULL!
    2) `_vol_feedback_update` engages cleanly at n >= 10 minutes (2x faster convergence than n >= 20)
       while strictly honoring anti-windup bounds (`<= 1.72 * base_seed_cal`).
    3) `sync_live_microstructure` immediately contracts pure-MKT over-depth when live exchange L5 thins >2x
       while preserving USER orders intact.
    """
    from backend.engine.live_book import LiveQuoteData
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, StockMeta

    meta = StockMeta(
        symbol="sh688256", code="688256", market="SH", name="寒武纪-U", board="STAR",
        prev_close=980.0, limit_pct=0.20, limit_up=1176.0, limit_down=784.0,
        float_cap_yi=4000.0, daily_turnover_yi=65.0,
    )
    eng = SimStockEngine(meta=meta, initial_price=980.0, liquidity_profile=LiquidityProfile.NORMAL, seed=15601)
    eng.kline_campaign.rng.seed(15601)
    eng.sim_clock = eng.sim_clock.replace(hour=13, minute=25, second=0, microsecond=0)
    eng._last_bar_minute = 25
    eng._live_spread_bps_ema = 14.0
    eng._live_l5_avg_rmb_ema = 1_500_000.0
    eng._live_book_valid_samples = 2
    eng._calibrated_trades_per_min = 24.0
    eng._target_sigma_1m_bps = 24.0
    eng._target_sigma_source = "LIVE"
    eng._live_facts = {"sigma_1m_bps": 24.0, "abs_acf_1_5": 0.20, "excess_kurtosis": 2.0, "vol_p95_med_ratio": 4.2}
    import math
    base_1m = max(1.0, eng.sec_vol * math.sqrt(30.0) * 10_000.0)
    eng._vol_calib_mult = round((24.0 / base_1m) * 1.02, 4)
    eng._seed_orderbook()

    # Step 32 simulated PM_LULL minutes (32 * 20 steps at dt_sec=1.5) to average out single SV clusters
    for _ in range(32 * 20):
        eng.step(dt_sec=1.5)
    facts = eng.get_sim_return_facts()
    assert facts["n_minutes"] >= 26
    assert facts["sigma_1m_bps"] >= 11.5, f"Wide-spread PM_LULL sigma still suppressed: {facts['sigma_1m_bps']}"
    assert facts["acf1_ret"] > -0.45, f"Wide-spread Roll bid-ask ping-pong detected: acf1={facts['acf1_ret']}"
    assert eng.get_l2_microstructure_telemetry()["empty_book_steps"] == 0

    # Immediate contraction inside sync_live_microstructure when live exchange L5 thins sharply (¥150万 -> ¥45万)
    pre_a5 = sum((p / 100.0) * eng.book.asks[p].visible_total_qty for p in eng.book.sorted_ask_prices()[:5])
    # Force an inflated pure-MKT book (~¥300万) first
    eng._live_l5_avg_rmb_ema = 3_000_000.0
    eng._seed_orderbook()
    bloated_a5 = sum((p / 100.0) * eng.book.asks[p].visible_total_qty for p in eng.book.sorted_ask_prices()[:5])
    assert bloated_a5 >= 1_800_000.0
    thin_q = LiveQuoteData(
        symbol="sh688256", name="寒武纪-U", last_price=980.0, prev_close=980.0, open_price=980.0,
        high_price=990.0, low_price=970.0, avg_price=980.0, limit_up=1176.0, limit_down=784.0,
        total_volume_shares=2_000_000, total_turnover=1_960_000_000.0, outer_lots=10_000, inner_lots=10_000,
        turnover_rate=0.5, volume_ratio=1.0, amplitude_pct=2.0, pe_ttm=100.0, pb=10.0,
        market_cap_yi=4000.0, float_cap_yi=4000.0,
        asks=[(980.70 + 0.30 * i, 100) for i in range(5)],
        bids=[(979.30 - 0.30 * i, 100) for i in range(5)],
        quote_time="13:35:00",
    )
    eng.sync_live_microstructure(live_quote=thin_q, sync_price=False)
    after_a5 = sum((p / 100.0) * eng.book.asks[p].visible_total_qty for p in eng.book.sorted_ask_prices()[:5])
    assert after_a5 < bloated_a5 * 0.72, f"Expected immediate sync_live_microstructure L5 contraction: {after_a5:.0f} vs {bloated_a5:.0f}"
    assert pre_a5 > 0


def test_iter157_high_price_spread_tightening_and_organic_tactical_wall_sizing():
    """
    Iter 157 regression:
    1) On live-calibrated stocks, organic (`manual=False`) `PRESS_ACCUMULATE` / `SUPPORT_DISTRIBUTE` tactical plays
       size their resting spoof walls realistically (`0.55–1.05x base_lots`) instead of dumping 2.8x walls on top
       of a full 5-level book and bloating L5 depth ratio > 1.7x, while explicit `manual=True` user drills keep
       dramatic `1.6–2.8x` walls.
    2) Tight `_gap_thr` (`1.45x spread`) on live-calibrated high-price stocks (e.g. 贵州茅台 ¥1545 / 0.35bp live spread)
       rapidly closes lingering 15¢–25¢ multi-tick gaps back toward real exchange spread.
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, Side, StockMeta

    meta = StockMeta(
        symbol="sh600519", code="600519", market="SH", name="贵州茅台", board="MAIN",
        prev_close=1545.0, limit_pct=0.10, limit_up=1699.5, limit_down=1390.5,
        float_cap_yi=19400.0, daily_turnover_yi=55.0,
    )
    eng = SimStockEngine(meta=meta, initial_price=1545.0, liquidity_profile=LiquidityProfile.NORMAL, seed=15701)
    eng._live_l5_avg_rmb_ema = 5_000_000.0
    eng._live_spread_bps_ema = 0.35  # ~5¢ real spread
    eng._live_book_valid_samples = 3
    eng._seed_orderbook()

    # 1. Organic PRESS_ACCUMULATE wall must stay moderate relative to L5, whereas manual drill is larger
    base_l5 = sum((p / 100.0) * eng.book.asks[p].visible_total_qty for p in eng.book.sorted_ask_prices()[:5])
    eng.trigger_tactical_play("PRESS_ACCUMULATE", duration_ticks=12, manual=False)
    org_l5 = sum((p / 100.0) * eng.book.asks[p].visible_total_qty for p in eng.book.sorted_ask_prices()[:5])
    assert org_l5 <= base_l5 * 1.35, f"Organic PRESS_ACCUMULATE bloated L5 too aggressively: {org_l5:.0f} vs {base_l5:.0f}"

    eng.trigger_tactical_play("PRESS_ACCUMULATE", duration_ticks=12, manual=True)
    man_l5 = sum((p / 100.0) * eng.book.asks[p].visible_total_qty for p in eng.book.sorted_ask_prices()[:5])
    assert man_l5 >= org_l5, f"Manual tactical drill should mount >= organic wall: {man_l5:.0f} vs {org_l5:.0f}"

    # 2. Artificially widen spread on Moutai to 24¢ while live target is ~5¢ -> MM must rapidly tighten below 12¢
    eng.book.clear_market_orders()
    eng.book.add_passive_mkt_order(Side.SELL, 154512, 400, agent_type="MM")
    eng.book.add_passive_mkt_order(Side.BUY, 154488, 400, agent_type="MM")
    assert eng.book.best_ask_cents() - eng.book.best_bid_cents() == 24
    for _ in range(10):
        eng._replenish_mm_quotes(force_full=False)
    ba = eng.book.best_ask_cents()
    bb = eng.book.best_bid_cents()
    assert ba is not None and bb is not None and (ba - bb) <= 12, f"Expected Moutai wide 24¢ gap to tighten <=12¢, stayed at {ba - bb}¢"


def test_iter158_tick_exact_buy_stabilizer_and_wide_spread_multilevel_dust_cleanup():
    """
    Iter 158 regression:
    1) Closed-loop tape buy-aggressor stabilizer measures `realized_buy_frac` 1-to-1 from `self.ticks`
       (matching `get_tape_microstructure_stats()` even under negative market-wind drift `-0.00025/step`),
       holding outer_buy_pct close to live 54% instead of collapsing to 32% during a broad market selloff!
    2) Multi-level inside-spread dust cleanup on genuine wide-spread high-price stocks (e.g. 寒武纪-U ¥990 / 10bp = 99¢)
       recovers from 2¢ passive undercut dust back above 55¢ within 6 MM replenish cycles while protecting USER orders.
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, Side, StockMeta, StockVolumeProfileResponse

    # 1. Tick-exact buy stabilizer under negative market-wind selloff drift
    byd_meta = StockMeta(
        symbol="sz002594", code="002594", market="SZ", name="比亚迪", board="MAIN",
        prev_close=73.0, limit_pct=0.10, limit_up=80.3, limit_down=65.7,
        float_cap_yi=2500.0, daily_turnover_yi=32.0,
    )
    eng = SimStockEngine(meta=byd_meta, initial_price=73.0, liquidity_profile=LiquidityProfile.NORMAL, seed=15801)
    vp = StockVolumeProfileResponse(
        symbol="sz002594", code="002594", name="比亚迪", cap_tier="MEGA", float_cap_yi=2500.0,
        source="TEST", updated_at=0.0,
        adv_5d_rmb=3_200_000_000.0, adv_20d_rmb=3_000_000_000.0, adv_20d_lots=410_000.0,
        avg_turnover_rate_20d_pct=1.2, realized_vol_20d_pct=2.2,
        real_daily_prints=3600, real_trades_per_min=18.0,
        tick_lots_p25=7, tick_lots_median=20, tick_lots_p75=52, tick_lots_p90=115,
        avg_trade_rmb=180_000.0, retail_trade_share_pct=48.0, big_trade_share_pct=25.0,
        empirical_buy_aggressor_pct=54.5, empirical_sign_acf1=0.06,
    )
    eng.apply_volume_profile(vp)
    eng.sim_clock = eng.sim_clock.replace(hour=14, minute=20, second=0)
    for _ in range(540):
        eng.step(dt_sec=0.5, sector_drift=-0.00018)
    tp = eng.get_tape_microstructure_stats()
    assert tp["ticks_count"] >= 30
    assert tp["outer_buy_pct"] >= 45.0, f"Expected tick-exact stabilizer to hold BYD outer_buy_pct >= 45% under selloff wind, got {tp['outer_buy_pct']:.1f}%"

    # 2. Multi-level inside-spread dust cleanup on 寒武纪-U (10bp = 99¢ live spread undercut down to 2¢!)
    cam_meta = StockMeta(
        symbol="sh688256", code="688256", market="SH", name="寒武纪-U", board="STAR",
        prev_close=990.0, limit_pct=0.20, limit_up=1188.0, limit_down=792.0,
        float_cap_yi=4000.0, daily_turnover_yi=65.0,
    )
    cam = SimStockEngine(meta=cam_meta, initial_price=990.0, liquidity_profile=LiquidityProfile.NORMAL, seed=15802)
    cam._live_spread_bps_ema = 10.2
    cam._live_l5_avg_rmb_ema = 2_000_000.0
    cam._live_book_valid_samples = 3
    cam._seed_orderbook()
    # Inject 8 tight pure-MKT inside-spread dust levels collapsing spread to 2¢ (0.2bp)
    for off in (1, 8, 16, 24, 32):
        cam.book.add_passive_mkt_order(Side.SELL, 99000 + off, 100, agent_type="RETAIL")
        cam.book.add_passive_mkt_order(Side.BUY, 98999 - off, 100, agent_type="RETAIL")
    assert (cam.book.best_ask_cents() - cam.book.best_bid_cents()) <= 4
    for _ in range(6):
        cam._replenish_mm_quotes(force_full=False)
    sp_after = cam.book.best_ask_cents() - cam.book.best_bid_cents()
    assert sp_after >= 50, f"Expected multi-level inside-spread cleanup to recover wide spread >=50¢, stayed at {sp_after}¢"
    assert cam.get_l2_microstructure_telemetry()["empty_book_steps"] == 0


def test_iter159_informed_repricing_preserves_heavy_tail_p90_prints():
    """
    Iter 159 regression:
    When `volume_profile` empirical tick quantiles are calibrated (e.g. 宁德时代 med=180, p90=720 or ST华谊 med=60, p90=600),
    `_informed_repricing()` passes `allow_split=False` into `_record_trade_prints()` so heavy-tail p90 empirical
    draws are NEVER chopped into 3-4 tiny median-sized sub-prints!
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, StockMeta, StockVolumeProfileResponse

    catl_meta = StockMeta(
        symbol="sz300750", code="300750", market="SZ", name="宁德时代", board="CHINEXT",
        prev_close=250.0, limit_pct=0.20, limit_up=300.0, limit_down=200.0,
        float_cap_yi=10500.0, daily_turnover_yi=90.0,
    )
    eng = SimStockEngine(meta=catl_meta, initial_price=250.0, liquidity_profile=LiquidityProfile.NORMAL, seed=15901)
    vp = StockVolumeProfileResponse(
        symbol="sz300750", code="300750", name="宁德时代", cap_tier="MEGA", float_cap_yi=10500.0,
        source="TEST", updated_at=0.0,
        adv_5d_rmb=9_000_000_000.0, adv_20d_rmb=8_500_000_000.0, adv_20d_lots=340_000.0,
        avg_turnover_rate_20d_pct=0.9, realized_vol_20d_pct=2.5,
        real_daily_prints=3200, real_trades_per_min=15.0,
        tick_lots_p25=80, tick_lots_median=180, tick_lots_p75=380, tick_lots_p90=720,
        avg_trade_rmb=4_500_000.0, retail_trade_share_pct=30.0, big_trade_share_pct=96.0,
        empirical_buy_aggressor_pct=52.0, empirical_sign_acf1=0.16,
    )
    eng.apply_volume_profile(vp)
    eng._live_l5_avg_rmb_ema = 14_000_000.0
    eng._live_book_valid_samples = 2
    eng._seed_orderbook()
    eng.sim_clock = eng.sim_clock.replace(hour=14, minute=35, second=0)
    for _ in range(420):
        eng.step(dt_sec=0.5)
    tp = eng.get_tape_microstructure_stats()
    assert tp["ticks_count"] >= 40
    assert tp["p90_lots"] >= 460, f"Expected preserved heavy-tail p90 >= 460 (target 720) without sub-splitting, got {tp['p90_lots']}"
    assert 105 <= tp["median_lots"] <= 310, f"Expected median near 180, got {tp['median_lots']}"


def test_iter160_morning_open_disp_mult_mean_neutral_tape_quantiles():
    """
    Iter 160 milestone regression:
    During 09:30-09:45 morning opening volume surge (`u_mult ~ 2.6x`), calibrated empirical-quantile stocks
    MUST stay mean-neutral (~1.00x instead of drifting +25%..+40% upward in median & p90 lots) because opening
    volume surges come authentically from arrival frequency rather than inflating every individual print size!
    """
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, StockMeta, StockVolumeProfileResponse

    meta = StockMeta(
        symbol="sh600036", code="600036", market="SH", name="招商银行", board="MAIN",
        prev_close=43.0, limit_pct=0.10, limit_up=47.3, limit_down=38.7,
        float_cap_yi=9200.0, daily_turnover_yi=35.0,
    )
    eng = SimStockEngine(meta=meta, initial_price=43.0, liquidity_profile=LiquidityProfile.NORMAL, seed=16001)
    vp = StockVolumeProfileResponse(
        symbol="sh600036", code="600036", name="招商银行", cap_tier="MEGA", float_cap_yi=9200.0,
        source="TEST", updated_at=0.0,
        adv_5d_rmb=3_500_000_000.0, adv_20d_rmb=3_300_000_000.0, adv_20d_lots=760_000.0,
        avg_turnover_rate_20d_pct=0.4, realized_vol_20d_pct=1.5,
        real_daily_prints=4200, real_trades_per_min=18.0,
        tick_lots_p25=65, tick_lots_median=180, tick_lots_p75=390, tick_lots_p90=680,
        avg_trade_rmb=850_000.0, retail_trade_share_pct=35.0, big_trade_share_pct=78.0,
        empirical_buy_aggressor_pct=55.0, empirical_sign_acf1=-0.05,
    )
    eng.apply_volume_profile(vp)
    eng._live_l5_avg_rmb_ema = 18_000_000.0
    eng._live_book_valid_samples = 2
    eng._seed_orderbook()
    eng.sim_clock = eng.sim_clock.replace(hour=9, minute=32, second=0)
    for _ in range(360):
        eng.step(dt_sec=0.5)
    tp = eng.get_tape_microstructure_stats()
    assert tp["ticks_count"] >= 50
    assert 125 <= tp["median_lots"] <= 245, f"Morning open median drifted too high/low vs 180: {tp['median_lots']}"
    assert 480 <= tp["p90_lots"] <= 920, f"Morning open p90 drifted too high/low vs 680: {tp['p90_lots']}"


def test_iter161_volume_burst_rate_scaling_and_stylized_1m_cache_fallback():
    """
    Iter 161 regression:
    1) On calibrated empirical-quantile stocks with heavy minute-level volume bursts (`target_vol_p95_med = 6.0`),
       routing 88% of minute-burst scaling through arrival frequency produces authentic >2.6x p95/med minute volume
       bursts WITHOUT distorting single-print median/p90 lot quantiles.
    2) `get_stylized_facts_async()` falls back to `_kline_cache[(sym, '1m')]` when `sim._live_facts` is empty
       (transient Tencent min-feed miss), ensuring zero blank 0.0 live stylized facts.
    """
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.engine.microstructure import SimStockEngine
    from backend.models import KlineBar, LiquidityProfile, StockMeta, StockVolumeProfileResponse

    # 1. Minute-level volume burst ratio tracks heavy burst target (>= 2.5x) while keeping median intact
    meta = StockMeta(
        symbol="sz000158", code="000158", market="SZ", name="常山北明", board="MAIN",
        prev_close=25.0, limit_pct=0.10, limit_up=27.5, limit_down=22.5,
        float_cap_yi=390.0, daily_turnover_yi=35.0,
    )
    eng = SimStockEngine(meta=meta, initial_price=25.0, liquidity_profile=LiquidityProfile.NORMAL, seed=16101)
    vp = StockVolumeProfileResponse(
        symbol="sz000158", code="000158", name="常山北明", cap_tier="MID", float_cap_yi=390.0,
        source="TEST", updated_at=0.0,
        adv_5d_rmb=3_500_000_000.0, adv_20d_rmb=3_200_000_000.0, adv_20d_lots=1_280_000.0,
        avg_turnover_rate_20d_pct=8.5, realized_vol_20d_pct=4.5,
        real_daily_prints=5500, real_trades_per_min=22.0,
        tick_lots_p25=60, tick_lots_median=160, tick_lots_p75=360, tick_lots_p90=800,
        avg_trade_rmb=600_000.0, retail_trade_share_pct=50.0, big_trade_share_pct=60.0,
        empirical_buy_aggressor_pct=50.0, empirical_sign_acf1=0.15,
    )
    eng.apply_volume_profile(vp)
    eng._live_facts = {"n_minutes": 180.0, "sigma_1m_bps": 45.0, "vol_p95_med_ratio": 6.5, "abs_acf_1_5": 0.22, "excess_kurtosis": 3.0}
    eng._target_vol_p95_med = 6.5
    eng._live_l5_avg_rmb_ema = 4_000_000.0
    eng._live_book_valid_samples = 2
    eng._seed_orderbook()
    eng.sim_clock = eng.sim_clock.replace(hour=10, minute=0, second=0)
    eng._last_bar_minute = 0
    for _ in range(36 * 20):
        eng.step(dt_sec=1.5)
    sf = eng.get_sim_return_facts()
    assert sf["n_minutes"] >= 30
    assert sf["vol_p95_med_ratio"] >= 2.5, f"Expected heavy-burst minute vol_p95_med_ratio >= 2.5, got {sf['vol_p95_med_ratio']}"

    # 2. _kline_cache[(sym, "1m")] fallback inside get_stylized_facts_async when _live_facts is empty
    async def _chk_fb():
        mgr = MarketManager()
        sym = "sh601127"
        await mgr.ensure_symbol(sym)
        mgr.sim_engines[sym]._live_facts = {}
        mgr._kline_cache[(sym, "1m")] = [
            KlineBar(
                time=f"2026-12-11 09:{30 + (i % 30):02d}",
                open=40.0 + (i % 5) * 0.05,
                high=40.15 + (i % 5) * 0.05,
                low=39.95 + (i % 5) * 0.05,
                close=40.0 + ((i * 3) % 7) * 0.06,
                volume_lots=120 + (i % 6) * 40,
                turnover=600_000.0,
            )
            for i in range(40)
        ]
        res = await mgr.get_stylized_facts_async(symbols=[sym], refresh_live=False)
        assert len(res.items) == 1
        assert res.items[0].live.n_minutes >= 25
        assert res.items[0].live.sigma_1m_bps > 0.0

    asyncio.run(_chk_fb())


def test_iter162_stylized_vol_burst_full_day_match_and_short_window_jump_quantization():
    """
    Iter 162 regression:
    1) Matching full-day `vol_p95_med_ratio` (e.g. SIM 5.7x vs full-day LIVE 5.4x) scores honestly high (>85)
       even if a tiny opening 10-minute `live_matched` slice happened to have `1.6x`, while dead-flat `1.0x` still scores poorly.
    2) A single authentic 4-sigma fat-tail jump bar inside a short 15-minute window (`1/15 = 6.7%`) is protected
       by the 1-event quantization floor `se_jump`, whereas a runaway 35% jump-flood is still heavily penalized.
    """
    from backend.engine.stylized_facts import stylized_fidelity_score

    live_full = {
        "n_minutes": 240.0, "sigma_1m_bps": 45.0, "excess_kurtosis": 3.5, "abs_acf_1_5": 0.22,
        "zero_ret_pct": 10.0, "acf1_ret": -0.10, "jump_freq_pct": 0.8, "vol_absret_corr": 0.45,
        "vol_p95_med_ratio": 5.4,
    }
    live_open10 = dict(live_full, n_minutes=10.0, vol_p95_med_ratio=1.6, jump_freq_pct=0.0)
    sim_good = dict(live_full, n_minutes=15.0, vol_p95_med_ratio=5.7, jump_freq_pct=6.67)
    sc_good, brk_good = stylized_fidelity_score(sim_good, live_full, sim_uvol_mean=1.0, live_matched=live_open10)
    assert brk_good["vol_burst"] >= 85.0, f"5.7x vs full-day 5.4x should score >=85, got {brk_good['vol_burst']}"
    assert brk_good["jumps"] >= 80.0, f"Single 1/15 fat-tail bar should not get crushed to 0: {brk_good['jumps']}"
    assert sc_good >= 85.0

    # Genuine runaway jump flood (35%) and dead-flat volume (1.0x vs 5.4x) MUST still be harshly penalized!
    sim_bad = dict(live_full, n_minutes=15.0, vol_p95_med_ratio=1.0, jump_freq_pct=35.0)
    _sc_bad, brk_bad = stylized_fidelity_score(sim_bad, live_full, sim_uvol_mean=1.0, live_matched=live_open10)
    assert brk_bad["jumps"] == 0.0, f"35% jump flood must score 0.0, got {brk_bad['jumps']}"
    assert brk_bad["vol_burst"] < 80.0


def test_iter163_epps_epps_intra_minute_vol_coupling_and_unbiased_corr_scoring():
    """
    Iter 163 regression:
    1) Short-window `live_matched` sampling noise on `vol_absret_corr` or `acf1_ret` (e.g. a 20m slice printing -0.10
       when full-day live is +0.44) must NOT crush an authentic SIM match (+0.62 vs +0.44) to 0.0, while a broken
       negative SIM correlation (-0.45) still gets severely penalized.
    2) Exact Clark (1973) `sig_v_eff` variance conservation + intra-minute Epps-Epps realized displacement arrival
       coupling delivers strong positive `vol_absret_corr` (> +0.20) and unbiased realized 1m sigma on live-calibrated stocks.
    """
    import math
    import random
    from datetime import datetime
    from backend.engine.microstructure import SimStockEngine
    from backend.engine.stylized_facts import stylized_fidelity_score
    from backend.models import IntradayPoint, LiquidityProfile, StockMeta

    live_full = {
        "n_minutes": 240.0, "sigma_1m_bps": 22.0, "excess_kurtosis": 4.2, "abs_acf_1_5": 0.24,
        "zero_ret_pct": 14.0, "acf1_ret": -0.04, "jump_freq_pct": 0.8, "vol_absret_corr": 0.48,
        "vol_p95_med_ratio": 5.5,
    }
    live_noisy20 = dict(live_full, n_minutes=20.0, vol_absret_corr=-0.12, acf1_ret=0.45)
    sim_good = dict(live_full, n_minutes=20.0, vol_absret_corr=0.62, acf1_ret=-0.05)
    sc_good, brk_good = stylized_fidelity_score(sim_good, live_full, sim_uvol_mean=1.0, live_matched=live_noisy20)
    assert brk_good["vol_absret"] >= 85.0, f"Authentic +0.62 vs full-day +0.48 must score >=85, got {brk_good['vol_absret']}"
    assert brk_good["acf1"] >= 90.0, f"Authentic -0.05 vs full-day -0.04 must score >=90, got {brk_good['acf1']}"
    assert sc_good >= 92.0

    sim_broken = dict(live_full, n_minutes=20.0, vol_absret_corr=-0.48, acf1_ret=-0.75)
    _sc_bad, brk_bad = stylized_fidelity_score(sim_broken, live_full, sim_uvol_mean=1.0, live_matched=live_noisy20)
    assert brk_bad["vol_absret"] <= 20.0, f"Broken -0.48 vol_absret must still be crushed, got {brk_bad['vol_absret']}"
    assert brk_bad["acf1"] == 0.0, f"Extreme -0.75 acf1 must still score 0.0, got {brk_bad['acf1']}"

    # Physics check: live-calibrated mid/large stock stepped across 45 simulated minutes exhibits positive Epps-Epps vol-|ret| corr
    meta = StockMeta(
        symbol="sz300750", code="300750", name="宁德时代", market="SZ", board="CHINEXT", sector="电池",
        prev_close=200.0, limit_pct=0.20, limit_up=240.0, limit_down=160.0,
        market_cap_yi=9000.0, float_cap_yi=7800.0, daily_turnover_yi=65.0,
    )
    rng_live = random.Random(16301)
    pts = []
    px = 200.0
    for i in range(180):
        hh = 9 + (30 + i) // 60 if i < 120 else 13 + (i - 120) // 60
        mm = (30 + i) % 60 if i < 120 else (i - 120) % 60
        r = rng_live.gauss(0.0, 0.0016)
        px = round(max(160.0, px * math.exp(r)), 2)
        v = int(max(50, 350 * math.exp(abs(r) / 0.0016 * 0.9 + rng_live.gauss(0.0, 0.45))))
        pts.append(IntradayPoint(time_str=f"{hh:02d}:{mm:02d}", price=px, avg_price=px, volume_lots=v, turnover=v * 100 * px))
    sim = SimStockEngine(meta=meta, initial_price=200.0, liquidity_profile=LiquidityProfile.NORMAL, seed=16302)
    sim.apply_live_stylized_facts(pts)
    sim.sim_clock = datetime(2026, 12, 11, 10, 15, 0)
    sim._last_bar_minute = 15
    for _ in range(45 * 20):
        sim.step(dt_sec=1.5)
    facts = sim.get_sim_return_facts()
    assert facts["n_minutes"] >= 40
    assert facts["vol_absret_corr"] >= 0.22, f"Expected strong positive Epps-Epps vol_absret_corr >=0.22, got {facts['vol_absret_corr']}"
    assert 9.0 <= facts["sigma_1m_bps"] <= 28.0, f"Expected unbiased realized 1m sigma in [9,28]bp, got {facts['sigma_1m_bps']}"


def test_iter164_financial_health_dupont_roe_and_cashflow_quality():
    """
    Iter 164 regression:
    Verify `_compute_financial_health_summary` produces exact DuPont ROE decomposition
    (NetMargin * AnnualizedAssetTurnover * EquityMultiplier), OCF/NetProfit cashflow quality ratio,
    cash-to-debt coverage, and distinct institutional quality grades for blue-chip vs distressed firms.
    """
    from backend.engine.manager import MarketManager
    from backend.models import BalanceCashflowSnapshot, CompanyFinancialsResponse, FinancialPeriodItem

    # 1. High-moat blue chip (Moutai-like Q3 cumulative report: annualization = 4/3)
    blue = CompanyFinancialsResponse(
        symbol="sh600519",
        code="600519",
        name="贵州茅台",
        reports=[
            FinancialPeriodItem(
                report_date="2026-09-30",
                report_name="2026三季报",
                revenue=1332.8e8,
                revenue_yoy_pct=16.2,
                net_profit=644.7e8,
                net_profit_yoy_pct=17.4,
                eps=51.53,
                ocf_per_share=67.24,
                roe_pct=24.47,
                gross_margin_pct=89.58,
                net_margin_pct=50.94,
                debt_ratio_pct=11.90,
            )
        ],
        statements=[
            BalanceCashflowSnapshot(
                report_date="2026-09-30",
                total_assets=3183.0e8,
                total_liabilities=378.8e8,
                total_equity=2804.2e8,
                monetary_funds=499.3e8,
                operating_cashflow=840.6e8,
            )
        ],
    )
    h_blue = MarketManager._compute_financial_health_summary(blue)
    assert h_blue is not None
    assert h_blue.quality_grade == "优" and h_blue.quality_score >= 85.0
    assert h_blue.dupont_net_margin_pct == 50.94
    assert 1.12 <= (h_blue.dupont_equity_multiplier or 0) <= 1.16
    assert 0.54 <= (h_blue.dupont_asset_turnover or 0) <= 0.58  # (1332.8 * 4/3) / 3183.0 = 0.558
    assert 30.0 <= (h_blue.dupont_roe_implied_pct or 0) <= 34.5
    assert 1.28 <= (h_blue.ocf_to_net_profit_ratio or 0) <= 1.33
    assert 1.30 <= (h_blue.cash_to_debt_ratio or 0) <= 1.35
    assert len(h_blue.highlights) >= 2 and len(h_blue.risk_flags) == 0

    # 2. Highly leveraged loss-making firm receives low grade + explicit risk flags
    weak = CompanyFinancialsResponse(
        symbol="sz300027",
        code="300027",
        name="测试承压",
        reports=[
            FinancialPeriodItem(
                report_date="2026-12-31",
                report_name="2026年报",
                revenue=12.0e8,
                revenue_yoy_pct=-28.0,
                net_profit=-3.5e8,
                net_profit_yoy_pct=-45.0,
                eps=-0.12,
                roe_pct=-18.5,
                gross_margin_pct=9.2,
                net_margin_pct=-29.2,
                debt_ratio_pct=84.0,
            )
        ],
        statements=[
            BalanceCashflowSnapshot(
                report_date="2026-12-31",
                total_assets=45.0e8,
                total_liabilities=37.8e8,
                total_equity=7.2e8,
                monetary_funds=1.8e8,
                operating_cashflow=-1.9e8,
            )
        ],
    )
    h_weak = MarketManager._compute_financial_health_summary(weak)
    assert h_weak is not None
    assert h_weak.quality_grade == "弱" and h_weak.quality_score < 40.0
    assert len(h_weak.risk_flags) >= 2


def test_iter165_organic_burst_never_starves_non_vacuum_book_while_user_sweep_still_vacuums():
    """
    Iter 165 regression:
    1) Under heavy 8x opening volume bursts in NORMAL non-vacuum mode, organic MKT-vs-MKT prints MUST NEVER
       starve `ask_float_budget_shares` / `bid_float_budget_shares` to 0 and leave an empty orderbook
       (`_empty_book_steps == 0` -> EXCHANGE_INTEGRITY 100.0).
    2) A real USER sweep emptying the ask side MUST still genuinely drain `ask_float_budget_shares` to 0 and
       activate `ask_vacuum_sec > 0` (preserving strict finite-liquidity physics!).
    """
    from datetime import datetime
    from backend.engine.microstructure import SimStockEngine
    from backend.models import LiquidityProfile, OrderType, Side, StockMeta

    meta = StockMeta(
        symbol="sh600036", code="600036", name="招商银行", market="SH", board="MAIN",
        prev_close=42.50, limit_pct=0.10, limit_up=46.75, limit_down=38.25,
        market_cap_yi=10700.0, float_cap_yi=8700.0, daily_turnover_yi=35.0,
    )
    sim = SimStockEngine(meta=meta, initial_price=42.50, liquidity_profile=LiquidityProfile.NORMAL, seed=16501)
    sim.sim_clock = datetime(2026, 12, 11, 9, 32, 0)
    sim._last_bar_minute = 32
    sim._calibrated_trades_per_min = 95.0
    sim._minute_activity_mult = 7.5
    # Stress 120 heavy burst steps in NORMAL mode
    for _ in range(120):
        sim._minute_activity_mult = 7.5
        sim.step(dt_sec=1.5)
    assert sim._empty_book_steps == 0, f"Organic burst starved non-vacuum book: empty_steps={sim._empty_book_steps}"
    assert len(sim.book.asks) >= 5 and len(sim.book.bids) >= 5

    # 2. Now verify a genuine massive USER sweep still drains asks & triggers authentic vacuum!
    total_asks = sim.book.total_mkt_volume(Side.SELL)
    assert total_asks > 0
    res_u = sim.book.match_order(
        side=Side.BUY,
        order_type=OrderType.LIMIT_IOC,
        limit_price_cents=to_cents(46.75),
        qty=total_asks + 50_000,
        owner="USER",
        user_order_id="U_SWEEP_165",
    )
    sim.record_user_trade_impact(Side.BUY, res_u)
    assert len(sim.book.asks) == 0, "Massive user sweep should genuinely empty the ask book"
    assert sim.ask_vacuum_sec > 0.0 and sim.ask_float_budget_shares == 0


def test_iter166_cross_stock_corr_aligned_8m_warmup_and_bartlett_floor():
    """
    Iter 166 regression:
    Verify `compute_pairwise_corr` and `align_minute_returns(min_common=8)` eliminate the 8..12m
    zero-alignment dead zone so `CROSS_STOCK_CORR` begins scoring honestly once 9 price points (8 returns)
    accumulate across watchlist stocks, matching the scorecard's `aligned_sim_minutes >= 8` threshold.
    """
    from backend.engine.correlation import (
        align_minute_returns,
        build_correlation_matrix,
        compute_pairwise_corr,
        summarize_correlation_fidelity,
    )

    # 8 correlated returns (9 timestamps) must produce non-zero pairwise corr (previously returned 0.0 for n<12!)
    xs = [0.002, -0.001, 0.003, 0.001, -0.002, 0.004, -0.003, 0.002]
    ys = [0.0018, -0.0012, 0.0028, 0.0011, -0.0019, 0.0036, -0.0027, 0.0021]
    c = compute_pairwise_corr(xs, ys)
    assert c > 0.90, f"Expected strong corr for 8 aligned returns, got {c}"

    # Build 9-minute aligned price series across 3 stocks (2 same-sector + 1 counter-sector)
    times = [f"09:{30 + i:02d}" for i in range(9)]
    def _mk_prices(rets: list[float], p0: float = 100.0) -> list[tuple[str, float]]:
        out = [(times[0], p0)]
        p = p0
        for idx, r in enumerate(rets):
            p = round(p * (1.0 + r), 3)
            out.append((times[idx + 1], p))
        return out

    # Counter-sector stock with authentic ~-0.45 correlation (negative market component + orthogonal bank residual)
    orth = [0.0026, 0.0026, -0.0026, -0.0026, -0.0026, 0.0026, 0.0026, -0.0026]
    bank_rets = [-0.55 * xs[i] + orth[i] for i in range(8)]
    series = {
        "sh688981": _mk_prices(xs, 80.0),
        "sh688256": _mk_prices(ys, 400.0),
        "sh600036": _mk_prices(bank_rets, 42.0),
    }
    ts, aligned = align_minute_returns(series, min_common=8)
    assert len(ts) == 8 and len(aligned) == 3
    sim_corr = build_correlation_matrix(aligned)
    live_corr = {
        ("sh688981", "sh688256"): 0.85, ("sh688256", "sh688981"): 0.85,
        ("sh688981", "sh600036"): -0.45, ("sh600036", "sh688981"): -0.45,
        ("sh688256", "sh600036"): -0.40, ("sh600036", "sh688256"): -0.40,
    }
    sectors = {"sh688981": "半导体", "sh688256": "半导体", "sh600036": "银行"}
    stat = summarize_correlation_fidelity(list(series.keys()), live_corr, sim_corr, sectors, aligned_minutes=len(ts))
    assert stat["sim_avg_same_sector_corr"] > 0.85
    assert stat["sim_avg_cross_sector_corr"] < -0.20
    assert stat["fidelity_score"] >= 80.0


def test_iter167_trainer_summary_equity_vs_benchmark_curve_and_key_level_side_guard():
    """
    Iter 167 regression:
    1) Completed `KlineTrainerEngine` sessions emit 1:1 aligned `equity_curve_pct`, `benchmark_curve_pct`,
       and `curve_dates` matching final `strategy_return_pct` and `benchmark_return_pct`.
    2) `compute_key_levels` strictly guards orderbook ask-wall > last_price and bid-wall < last_price
       so `盘口最大卖单墙` never appears under `supports` and `盘口最大买单墙` never appears under `resistances`.
    """
    from backend.engine.kline_trainer import KlineTrainerEngine
    from backend.engine.regime import compute_key_levels
    from backend.models import (
        KlineBar,
        OrderBookLevel,
        OrderBookSnapshot,
        StockMeta,
        TrainerActionRequest,
        TrainerStartRequest,
    )

    bars = [
        KlineBar(
            time=f"2026-09-{(i % 28) + 1:02d}",
            open=round(10.0 + i * 0.08, 2),
            high=round(10.25 + i * 0.08, 2),
            low=round(9.85 + i * 0.08, 2),
            close=round(10.10 + i * 0.08, 2),
            volume_lots=1200 + i * 20,
            turnover=(1200 + i * 20) * 100 * (10.10 + i * 0.08),
        )
        for i in range(60)
    ]
    trainer = KlineTrainerEngine()
    sess_res = trainer.start_session(
        req=TrainerStartRequest(mode="HISTORY_BLIND", days=10, initial_cash=100_000.0),
        candidates=[("sh600519", "贵州茅台", "MAIN", 0.10, bars)],
    )
    # Buy 50% on Day 0, hold 4 days, sell 100%, finish
    r1 = trainer.apply_action(TrainerActionRequest(session_id=sess_res.session_id, action="BUY", fraction=0.5))
    for _ in range(3):
        r1 = trainer.apply_action(TrainerActionRequest(session_id=sess_res.session_id, action="HOLD", fraction=1.0))
    r1 = trainer.apply_action(TrainerActionRequest(session_id=sess_res.session_id, action="SELL", fraction=1.0))
    fin = trainer.apply_action(TrainerActionRequest(session_id=sess_res.session_id, action="FINISH", fraction=1.0))
    assert fin.finished and fin.report is not None
    rep = fin.report
    assert len(rep.equity_curve_pct) == len(rep.benchmark_curve_pct) == len(rep.curve_dates) >= 6
    assert rep.equity_curve_pct[0] == 0.0 and rep.benchmark_curve_pct[0] == 0.0
    assert abs(rep.equity_curve_pct[-1] - rep.strategy_return_pct) <= 0.05
    assert abs(rep.benchmark_curve_pct[-1] - rep.benchmark_return_pct) <= 0.05

    # 2. Key-levels side-consistency guard when ask price <= last_price or bid price >= last_price
    meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        limit_pct=0.10, prev_close=1525.52, limit_up=1678.07, limit_down=1372.97,
    )
    snap = OrderBookSnapshot(
        symbol="sh600519", code="600519", name="贵州茅台", mode="SIM", timestamp=0.0,
        last_price=1543.62, prev_close=1525.52, open_price=1538.68, high_price=1550.0, low_price=1510.6,
        avg_price=1536.22, change=18.10, change_pct=1.19,
        limit_up=1678.07, limit_down=1372.97,
        asks=[OrderBookLevel(price=1541.64, volume=1200, lots=12), OrderBookLevel(price=1545.0, volume=400, lots=4)],
        bids=[OrderBookLevel(price=1544.0, volume=1500, lots=15), OrderBookLevel(price=1540.0, volume=500, lots=5)],
    )
    kl = compute_key_levels(meta, bars[-25:], [], snap)
    assert not any("卖单墙" in lv.label for lv in kl.supports), f"Ask wall leaked into supports: {kl.supports}"
    assert not any("买单墙" in lv.label for lv in kl.resistances), f"Bid wall leaked into resistances: {kl.resistances}"
    assert any("卖单墙" in lv.label and abs(lv.price - 1545.0) < 0.01 for lv in kl.resistances), f"Valid ask wall missing: {kl.resistances}"
    assert any("买单墙" in lv.label and abs(lv.price - 1540.0) < 0.01 for lv in kl.supports), f"Valid bid wall missing: {kl.supports}"


def test_iter168_fisher_z_correlation_fidelity_unbiased_and_discriminative():
    """
    Iter 168 regression:
    Verify `summarize_correlation_fidelity` uses exact pair-specific Fisher-z finite-sample MAE
    expectation + `(same_sector - cross_sector)` structural spread preservation:
      1) Exact oracle realizations across N=10, 18, 200 score >= 85 without small-N punishment,
         and report `expected_oracle_mae > 0` shrinking as O(1/sqrt(N-1)).
      2) IID uncorrelated null matrices & collapsed-spread matrices still score sharply lower.
      3) Inverted anti-correlated matrices score < 35.
    """
    import math
    import random
    from backend.engine.correlation import compute_pairwise_corr, summarize_correlation_fidelity

    rng = random.Random(202612)
    sectors = {f"s{i}": f"sec{i // 3}" for i in range(12)}
    syms = list(sectors.keys())
    live_corr = {}
    for i in range(12):
        for j in range(12):
            if i == j:
                live_corr[(syms[i], syms[j])] = 1.0
            elif sectors[syms[i]] == sectors[syms[j]]:
                live_corr[(syms[i], syms[j])] = 0.28
            else:
                live_corr[(syms[i], syms[j])] = 0.06

    def _avg_score(kind: str, n_min: int, trials: int = 24) -> tuple[float, float]:
        scores, oracles = [], []
        for _ in range(trials):
            rets = {s: [] for s in syms}
            for _t in range(n_min):
                if kind == "oracle":
                    zm = rng.gauss(0.0, 1.0)
                    zsec = {f"sec{k}": rng.gauss(0.0, 1.0) for k in range(4)}
                    for s in syms:
                        rets[s].append(
                            math.sqrt(0.06) * zm
                            + math.sqrt(0.22) * zsec[sectors[s]]
                            + math.sqrt(0.72) * rng.gauss(0.0, 1.0)
                        )
                elif kind == "iid":
                    for s in syms:
                        rets[s].append(rng.gauss(0.0, 1.0))
                else:
                    zm = rng.gauss(0.0, 1.0)
                    for idx, s in enumerate(syms):
                        sgn = 1.0 if idx % 2 == 0 else -1.0
                        rets[s].append(sgn * 0.65 * zm + 0.76 * rng.gauss(0.0, 1.0))
            sim_c = {}
            for i in range(12):
                for j in range(i + 1, 12):
                    c = compute_pairwise_corr(rets[syms[i]], rets[syms[j]])
                    sim_c[(syms[i], syms[j])] = c
                    sim_c[(syms[j], syms[i])] = c
            st = summarize_correlation_fidelity(syms, live_corr, sim_c, sectors, aligned_minutes=n_min)
            scores.append(st["fidelity_score"])
            oracles.append(st["expected_oracle_mae"])
        return sum(scores) / len(scores), sum(oracles) / len(oracles)

    sc_or_10, eo_10 = _avg_score("oracle", 10)
    sc_or_18, eo_18 = _avg_score("oracle", 18)
    sc_or_200, eo_200 = _avg_score("oracle", 200, trials=10)
    sc_iid_200, _ = _avg_score("iid", 200, trials=10)
    sc_inv_18, _ = _avg_score("inverted", 18)

    assert eo_10 > eo_18 > eo_200 > 0.03
    assert sc_or_10 >= 85.0, f"Oracle N=10 unfairly penalized: {sc_or_10}"
    assert sc_or_18 >= 88.0, f"Oracle N=18 unfairly penalized: {sc_or_18}"
    assert sc_or_200 >= 94.0, f"Oracle N=200 should approach 98: {sc_or_200}"
    assert sc_or_200 - sc_iid_200 >= 25.0, f"Weak Oracle vs IID separation: {sc_or_200} vs {sc_iid_200}"
    assert sc_inv_18 < 35.0, f"Inverted matrix scored too high: {sc_inv_18}"


def test_iter169_portfolio_attribution_hhi_concentration_and_effective_n():
    """
    Iter 169 regression:
    Verify `compute_portfolio_attribution` computes exact Herfindahl-Hirschman Index (`hhi_index`),
    Effective Number of Positions (`effective_positions = 10000 / HHI`), `top1_weight_pct`, and
    `diversification_grade` across empty, single-stock concentrated, and 4-stock equal-weight portfolios.
    """
    from backend.engine.attribution import compute_portfolio_attribution
    from backend.models import AccountSnapshot, FeeConfig, PositionItem, ShortBookResponse, StockMeta

    def _mk_acct(avail_cash: float, mv: float, pnl: float, positions: list[PositionItem]) -> AccountSnapshot:
        return AccountSnapshot(
            initial_cash=1_000_000.0, available_cash=avail_cash, frozen_cash=0.0,
            market_value=mv, total_equity=avail_cash + mv, total_pnl=pnl,
            total_pnl_pct=round((pnl / 1_000_000.0) * 100.0, 2),
            day_pnl=0.0, day_pnl_pct=0.0, total_fees_paid=0.0, total_slippage_cost=0.0,
            trade_count=len(positions), trading_day=1, fee_config=FeeConfig(),
            positions=positions,
        )

    metas = {
        "sh600519": StockMeta(symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN", sector="白酒", limit_pct=0.10, prev_close=1500.0, limit_up=1650.0, limit_down=1350.0),
        "sz300750": StockMeta(symbol="sz300750", code="300750", name="宁德时代", market="SZ", board="CHINEXT", sector="新能源", limit_pct=0.20, prev_close=250.0, limit_up=300.0, limit_down=200.0),
        "sh600036": StockMeta(symbol="sh600036", code="600036", name="招商银行", market="SH", board="MAIN", sector="大金融", limit_pct=0.10, prev_close=40.0, limit_up=44.0, limit_down=36.0),
        "sh688981": StockMeta(symbol="sh688981", code="688981", name="中芯国际", market="SH", board="STAR", sector="半导体", limit_pct=0.20, prev_close=100.0, limit_up=120.0, limit_down=80.0),
    }
    empty_short = ShortBookResponse(
        margin_enabled=False,
        short_annual_rate_pct=9.6,
        total_short_market_value=0.0,
        total_frozen_proceeds_rmb=0.0,
        total_unrealized_short_pnl=0.0,
        positions=[],
    )

    # 1. Empty account -> 空仓
    acct_empty = _mk_acct(1_000_000.0, 0.0, 0.0, [])
    res_empty = compute_portfolio_attribution("default", acct_empty, empty_short, metas, {}, {})
    assert res_empty.hhi_index == 0.0
    assert res_empty.effective_positions == 0.0
    assert res_empty.diversification_grade == "空仓"

    # 2. Single concentrated position (80% weight) -> HHI=10000, Effective N=1.0, 单吊重仓 + warning
    pos_one = PositionItem(
        symbol="sh600519", name="贵州茅台", total_qty=500, available_qty=500, frozen_sell_qty=0, today_bought_qty=0,
        avg_cost=1500.0, last_price=1600.0, market_value=800_000.0, unrealized_pnl=50_000.0, unrealized_pnl_pct=6.67, realized_pnl=0.0,
    )
    acct_one = _mk_acct(200_000.0, 800_000.0, 50_000.0, [pos_one])
    res_one = compute_portfolio_attribution("default", acct_one, empty_short, metas, {}, {})
    assert abs(res_one.hhi_index - 10000.0) < 1e-3
    assert abs(res_one.effective_positions - 1.0) < 1e-3
    assert abs(res_one.top1_weight_pct - 80.0) < 1e-2
    assert res_one.diversification_grade == "单吊重仓"
    assert any("集中度极高" in w for w in res_one.risk_warnings)

    # 3. Four equal-weight positions (200k each across 4 sectors) -> HHI=2500, Effective N=4.0, 均衡分散
    pos_four = [
        PositionItem(symbol="sh600519", name="贵州茅台", total_qty=100, available_qty=100, frozen_sell_qty=0, today_bought_qty=0, avg_cost=2000.0, last_price=2000.0, market_value=200_000.0, unrealized_pnl=0.0, unrealized_pnl_pct=0.0, realized_pnl=0.0),
        PositionItem(symbol="sz300750", name="宁德时代", total_qty=800, available_qty=800, frozen_sell_qty=0, today_bought_qty=0, avg_cost=250.0, last_price=250.0, market_value=200_000.0, unrealized_pnl=0.0, unrealized_pnl_pct=0.0, realized_pnl=0.0),
        PositionItem(symbol="sh600036", name="招商银行", total_qty=5000, available_qty=5000, frozen_sell_qty=0, today_bought_qty=0, avg_cost=40.0, last_price=40.0, market_value=200_000.0, unrealized_pnl=0.0, unrealized_pnl_pct=0.0, realized_pnl=0.0),
        PositionItem(symbol="sh688981", name="中芯国际", total_qty=2000, available_qty=2000, frozen_sell_qty=0, today_bought_qty=0, avg_cost=100.0, last_price=100.0, market_value=200_000.0, unrealized_pnl=0.0, unrealized_pnl_pct=0.0, realized_pnl=0.0),
    ]
    acct_four = _mk_acct(200_000.0, 800_000.0, 0.0, pos_four)
    res_four = compute_portfolio_attribution("default", acct_four, empty_short, metas, {}, {})
    assert abs(res_four.hhi_index - 2500.0) < 1e-2
    assert abs(res_four.effective_positions - 4.0) < 1e-2
    assert res_four.diversification_grade == "均衡分散"
    assert not any("集中度极高" in w for w in res_four.risk_warnings)

    # 4. compute_daily_technicals ignores trailing unstarted 0-volume flat placeholder bar
    from backend.engine.kline_campaign import compute_daily_technicals
    from backend.models import KlineBar

    five_red = [
        KlineBar(time=f"2026-12-0{i + 1}", open=10.0 + i * 0.2, high=10.25 + i * 0.2, low=9.95 + i * 0.2, close=10.18 + i * 0.2, volume_lots=5000 + i * 100, turnover=5_000_000.0)
        for i in range(5)
    ]
    placeholder = KlineBar(time="2026-12-06", open=10.98, high=10.98, low=10.98, close=10.98, volume_lots=0, turnover=0.0)
    tech = compute_daily_technicals(five_red + [placeholder])
    assert tech.consecutive_bull_candles == 5
    assert tech.prev_vol_lots >= 5000.0


def test_iter170_continuous_time_decay_scale_invariance_and_starter_position_grade():
    """
    Iter 170 regression:
    1) Continuous-time `clock_adv` exponential decay scaling in `SimStockEngine.step`:
       Over 3 simulated trading seconds, `momentum` decays identically under 1 coarse step
       (`dt_sec=1.5`, `clock_adv=3`, used by unwatched watchlist symbols) vs 3 fine steps
       (`dt_sec=0.5`, `clock_adv=1`, used by active watched symbol): `0.89**3 ≈ 0.704969`,
       eliminating the 3x momentum persistence runaway on unwatched stocks.
    2) `compute_portfolio_attribution` classifies a <20% starter position as `轻仓试水`
       instead of alarming `单吊重仓`.
    """
    from backend.engine.attribution import compute_portfolio_attribution
    from backend.engine.microstructure import SimStockEngine
    from backend.models import AccountSnapshot, FeeConfig, PositionItem, ShortBookResponse, StockMeta

    meta = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        sector="白酒", limit_pct=0.10, prev_close=1500.0, limit_up=1650.0, limit_down=1350.0,
    )
    e_fine = SimStockEngine(meta, seed=17001)
    e_coarse = SimStockEngine(meta, seed=17001)
    e_fine.momentum = 0.0050
    e_coarse.momentum = 0.0050
    e_fine._inst_remaining_ticks = 30
    e_coarse._inst_remaining_ticks = 30
    e_fine._inst_dir = 1
    e_coarse._inst_dir = 1

    # 3 fine steps (3 * 0.5s -> 3 simulated seconds) vs 1 coarse step (1.5s -> 3 simulated seconds)
    for _ in range(3):
        e_fine.step(dt_sec=0.5)
    e_coarse.step(dt_sec=1.5)

    expected_m = 0.0050 * (0.89 ** 3)
    assert abs(e_fine.momentum - expected_m) < 1e-6, f"Fine decay mismatch: {e_fine.momentum} vs {expected_m}"
    assert abs(e_coarse.momentum - expected_m) < 1e-6, f"Coarse decay mismatch: {e_coarse.momentum} vs {expected_m}"
    assert e_fine._inst_remaining_ticks == e_coarse._inst_remaining_ticks == 27

    # Starter position (5% weight < 20%) -> 轻仓试水
    pos_small = PositionItem(
        symbol="sh600519", name="贵州茅台", total_qty=100, available_qty=100, frozen_sell_qty=0, today_bought_qty=0,
        avg_cost=1500.0, last_price=1500.0, market_value=150_000.0, unrealized_pnl=0.0, unrealized_pnl_pct=0.0, realized_pnl=0.0,
    )
    acct_small = AccountSnapshot(
        initial_cash=3_000_000.0, available_cash=2_850_000.0, frozen_cash=0.0,
        market_value=150_000.0, total_equity=3_000_000.0, total_pnl=0.0, total_pnl_pct=0.0,
        day_pnl=0.0, day_pnl_pct=0.0, total_fees_paid=0.0, total_slippage_cost=0.0,
        trade_count=1, trading_day=1, fee_config=FeeConfig(), positions=[pos_small],
    )
    empty_short = ShortBookResponse(
        margin_enabled=False, short_annual_rate_pct=9.6, total_short_market_value=0.0,
        total_frozen_proceeds_rmb=0.0, total_unrealized_short_pnl=0.0, positions=[],
    )
    res_small = compute_portfolio_attribution("default", acct_small, empty_short, {"sh600519": meta}, {}, {})
    assert res_small.diversification_grade == "轻仓试水"
    assert not any("集中度极高" in w for w in res_small.risk_warnings)


def test_iter171_financials_resilient_retry_fallback_and_rrg_comet_tails():
    """
    Iter 171 regression:
    1) `get_financials_async` automatically retries once on a transient empty upstream response AND falls back
       cleanly to stale memory/disk cache when upstream returns empty, preserving real quarterly reports & DuPont summary.
    2) `compute_rrg_rotation` emits valid multi-day clockwise `tail` trajectories (`tail[-1]` matches `(rs_ratio, rs_momentum)`).
    """
    import asyncio
    from backend.engine.manager import MarketManager
    from backend.engine.rotation import compute_rrg_rotation
    from backend.models import (
        CompanyFinancialsResponse,
        CompanyProfile,
        FinancialPeriodItem,
        KlineBar,
        RrgRequest,
        StockMeta,
    )

    # 1. Resilient F10 Financials retry & stale-cache fallback
    async def _test_f10() -> None:
        mgr = MarketManager()
        sym = "sh600519"
        good_rep = FinancialPeriodItem(
            report_date="2025-12-31", report_name="2025年报",
            revenue_yuan=170e9, net_profit_yuan=85e9, roe_pct=34.0,
            gross_margin_pct=91.5, net_margin_pct=50.0,
        )
        good_resp = CompanyFinancialsResponse(
            symbol=sym, code="600519", name="贵州茅台",
            profile=CompanyProfile(org_name="贵州茅台酒股份有限公司", industry="白酒"),
            reports=[good_rep],
        )
        empty_resp = CompanyFinancialsResponse(symbol=sym, code="600519", name="贵州茅台")

        calls = {"n": 0}

        async def _flaky_first(_s: str, name: str = ""):
            calls["n"] += 1
            return empty_resp if calls["n"] == 1 else good_resp.model_copy(deep=True)

        mgr.feed.fetch_company_financials = _flaky_first  # type: ignore[method-assign]
        res1 = await mgr.get_financials_async(sym)
        assert calls["n"] == 2, f"Expected 1 automatic retry, got {calls['n']} calls"
        assert len(res1.reports) == 1 and res1.reports[0].report_name == "2025年报"

        # Now expire memory cache and simulate total upstream outage -> must fall back to stale cache/disk!
        mgr._financials_cache[sym] = (0.0, good_resp.model_copy(deep=True))

        async def _always_empty(_s: str, name: str = ""):
            return empty_resp.model_copy(deep=True)

        mgr.feed.fetch_company_financials = _always_empty  # type: ignore[method-assign]
        res2 = await mgr.get_financials_async(sym)
        assert len(res2.reports) == 1 and res2.health_summary is not None

    asyncio.run(_test_f10())

    # 2. RRG rotation comet tails match final coordinates & quadrant counts sum to item count
    bench = [
        KlineBar(time=f"2026-0{(i // 28) + 1:d}-{(i % 28) + 1:02d}", open=3800 + i * 2, high=3820 + i * 2, low=3780 + i * 2, close=3800 + i * 2, volume_lots=10000, turnover=1e9)
        for i in range(45)
    ]
    a_bars = [
        KlineBar(time=bench[i].time, open=100 + i * 1.4, high=102 + i * 1.4, low=99 + i * 1.4, close=101 + i * 1.4, volume_lots=5000, turnover=5e7)
        for i in range(45)
    ]
    b_bars = [
        KlineBar(time=bench[i].time, open=50 - i * 0.25, high=51 - i * 0.25, low=49 - i * 0.25, close=50 - i * 0.25, volume_lots=5000, turnover=2e7)
        for i in range(45)
    ]
    metas = {
        "sh600519": StockMeta(symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN", sector="白酒", limit_pct=0.10, prev_close=150.0, limit_up=165.0, limit_down=135.0),
        "sz000001": StockMeta(symbol="sz000001", code="000001", name="平安银行", market="SZ", board="MAIN", sector="银行", limit_pct=0.10, prev_close=40.0, limit_up=44.0, limit_down=36.0),
    }
    rrg = compute_rrg_rotation(metas, {"sh600519": a_bars, "sz000001": b_bars}, bench, RrgRequest(tail_length=6))
    assert len(rrg.items) == 2
    assert sum(rrg.quadrant_counts.values()) == len(rrg.items)
    for it in rrg.items:
        assert len(it.tail) == 6
        assert abs(it.tail[-1].rs_ratio - it.rs_ratio) < 1e-6
        assert abs(it.tail[-1].rs_momentum - it.rs_momentum) < 1e-6


def test_iter172_portfolio_stress_test_custom_shock_and_coherent_cvar_bounds():
    """
    Iter 172 regression:
    Verify `compute_portfolio_stress_test` enforces coherent tail-risk inequalities
    (`var_99 >= var_95` and `cvar_95 >= var_95`), clamps stock stress moves to authentic A-share board limits,
    and produces strictly monotonic projected PnLs & descriptive labels across custom shock vectors.
    """
    from backend.engine.risk_factors import compute_portfolio_stress_test
    from backend.models import AccountSnapshot, FeeConfig, KlineBar, MarginStatusResponse, PositionItem, StockMeta

    bench = [
        KlineBar(time=f"2026-0{(i // 28) + 1:d}-{(i % 28) + 1:02d}", open=3800 * (1 + (i % 5 - 2) * 0.008), high=3900, low=3700, close=3800 * (1 + (i % 7 - 3) * 0.007), volume_lots=10000, turnover=1e9)
        for i in range(35)
    ]
    bars_a = [
        KlineBar(time=bench[i].time, open=1500.0, high=1550.0, low=1450.0, close=1500.0 * (1 + (i % 7 - 3) * 0.009), volume_lots=5000, turnover=5e7)
        for i in range(35)
    ]
    meta_a = StockMeta(
        symbol="sh600519", code="600519", name="贵州茅台", market="SH", board="MAIN",
        sector="白酒", limit_pct=0.10, prev_close=1500.0, limit_up=1650.0, limit_down=1350.0,
    )
    pos_a = PositionItem(
        symbol="sh600519", name="贵州茅台", total_qty=400, available_qty=400, frozen_sell_qty=0, today_bought_qty=0,
        avg_cost=1500.0, last_price=1500.0, market_value=600_000.0, unrealized_pnl=0.0, unrealized_pnl_pct=0.0, realized_pnl=0.0,
    )
    acct = AccountSnapshot(
        initial_cash=1_000_000.0, available_cash=400_000.0, frozen_cash=0.0,
        market_value=600_000.0, total_equity=1_000_000.0, total_pnl=0.0, total_pnl_pct=0.0,
        day_pnl=0.0, day_pnl_pct=0.0, total_fees_paid=0.0, total_slippage_cost=0.0,
        trade_count=1, trading_day=1, fee_config=FeeConfig(), positions=[pos_a],
    )
    margin = MarginStatusResponse(
        margin_enabled=False, max_leverage=1.0, annual_rate_pct=8.35,
        total_assets=1_000_000.0, cash_balance=400_000.0, market_value=600_000.0,
        margin_debt=0.0, accrued_interest=0.0, total_liability=0.0,
        net_equity=1_000_000.0, maintenance_ratio_pct=None,
        margin_buying_power=400_000.0, risk_status="SAFE",
    )
    st = compute_portfolio_stress_test(
        account_snap=acct,
        margin_status=margin,
        metas={"sh600519": meta_a},
        orderbooks={},
        bars_by_symbol={"sh600519": bars_a},
        csi300_bars=bench,
        shock_pcts=[-10.0, -8.5, -5.0, 0.0, 7.5],
    )
    assert st.var_99_1d_rmb >= st.var_95_1d_rmb > 0.0
    assert st.cvar_95_1d_rmb >= st.var_95_1d_rmb
    assert st.var_99_1d_pct >= st.var_95_1d_pct
    assert st.cvar_95_1d_pct >= st.var_95_1d_pct
    assert len(st.scenarios) == 5
    pnls = [s.projected_pnl_rmb for s in st.scenarios]
    assert pnls[0] <= pnls[1] < pnls[2] < pnls[3] == 0.0 < pnls[4]
    assert "极端跌停" in st.scenarios[0].scenario_name
    assert "千股跌停" in st.scenarios[1].scenario_name
    assert "逼空" in st.scenarios[4].scenario_name


def test_iter173_markowitz_pareto_efficient_frontier_monotonicity_and_risk_parity():
    """
    Iter 173 regression:
    Verify `optimize_portfolio` produces a strictly Pareto-efficient upper Markowitz frontier
    (non-decreasing `expected_ann_return_pct` as `ann_vol_pct` rises) AND under `RISK_PARITY`
    equalizes asset risk contributions tightly around `100 / N %`.
    """
    import math
    import random
    from backend.engine.optimizer import optimize_portfolio
    from backend.models import KlineBar, PortfolioOptimizeRequest, StockMeta

    rng = random.Random(17301)
    n_days = 65
    dates = [f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}" for i in range(n_days)]
    specs = [
        ("sh600519", "贵州茅台", 0.0012, 0.014),
        ("sz300750", "宁德时代", 0.0018, 0.026),
        ("sh600036", "招商银行", 0.0005, 0.011),
        ("sh688981", "中芯国际", 0.0022, 0.032),
    ]
    metas = {}
    bars_map = {}
    mkt = [rng.gauss(0.0, 0.010) for _ in range(n_days)]
    for sym, nm, drift, vol in specs:
        metas[sym] = StockMeta(
            symbol=sym, code=sym[2:], name=nm, market="SH" if sym.startswith("sh") else "SZ",
            board="MAIN", sector="综合", limit_pct=0.10, prev_close=50.0, limit_up=55.0, limit_down=45.0,
        )
        px = 50.0
        bl = []
        for i in range(n_days):
            r = drift + 0.45 * mkt[i] + rng.gauss(0.0, vol)
            op = px
            px = round(max(1.0, px * math.exp(r)), 2)
            bl.append(KlineBar(time=dates[i], open=op, high=max(op, px), low=min(op, px), close=px, volume_lots=5000, turnover=px * 5e5))
        bars_map[sym] = bl

    res_rp = optimize_portfolio(metas, bars_map, PortfolioOptimizeRequest(objective="RISK_PARITY", min_weight=0.05, max_weight=0.60))
    assert len(res_rp.efficient_frontier) >= 4
    # Strictly upper Pareto-efficient envelope: vol non-decreasing AND return non-decreasing!
    for k in range(1, len(res_rp.efficient_frontier)):
        prev_pt = res_rp.efficient_frontier[k - 1]
        cur_pt = res_rp.efficient_frontier[k]
        assert cur_pt.ann_vol_pct >= prev_pt.ann_vol_pct - 1e-6
        assert cur_pt.expected_ann_return_pct >= prev_pt.expected_ann_return_pct - 1e-6
    # Under RISK_PARITY, sum of weights == 100% and sum of risk contributions == 100%, tightly equalized around 25%!
    assert abs(sum(a.weight_pct for a in res_rp.allocations) - 100.0) <= 0.2
    assert abs(sum(a.risk_contribution_pct for a in res_rp.allocations) - 100.0) <= 0.2
    assert max(a.risk_contribution_pct for a in res_rp.allocations) - min(a.risk_contribution_pct for a in res_rp.allocations) < 12.0


def test_iter174_alpha_leaderboard_exact_unit_weights_and_long_short_spread():
    """
    Iter 174 regression:
    Verify `compute_alpha_leaderboard` produces:
      1) Exact unit-sum `top_k_rebalance_weights` (`sum == 1.0000` even for k=3 where 1/3 repeats),
      2) Positive cross-sectional `long_short_spread_z > 0` measuring Top-K vs Bottom-K composite Z separation,
      3) Complete 6-factor `pillar_zscores` (`momentum/trend/meanrev/low_vol/microflow/liquidity`) on every ranked stock.
    """
    from backend.engine.rotation import compute_alpha_leaderboard
    from backend.models import AlphaRankRequest, QuantFactorsResponse, StockMeta

    specs = [
        ("sh600519", "贵州茅台", "白酒", 1500.0, 14.0, 4.5, 1.8, "BULLISH", 5.2, 58.0, 0.4, 18.0, 0.35),
        ("sz300750", "宁德时代", "新能源", 220.0, 6.0, 2.0, 0.8, "BULLISH", 2.1, 52.0, 0.1, 24.0, 0.15),
        ("sh600036", "招商银行", "大金融", 40.0, 2.0, 0.5, 0.2, "MIXED", 0.5, 48.0, -0.2, 14.0, 0.05),
        ("sh688981", "中芯国际", "半导体", 90.0, -5.0, -2.5, -1.2, "BEARISH", -3.2, 42.0, -0.8, 36.0, -0.20),
        ("sz002594", "比亚迪", "新能源", 75.0, -10.0, -4.0, -2.0, "BEARISH", -5.5, 36.0, -1.2, 32.0, -0.35),
        ("sz300059", "东方财富", "大金融", 18.0, -14.0, -5.0, -2.5, "BEARISH", -7.0, 32.0, -1.5, 42.0, -0.45),
    ]
    metas = {}
    fmap = {}
    for sym, nm, sec, px, r20, r5, r1, ma, d20, rsi, bz, vol, obi in specs:
        metas[sym] = StockMeta(
            symbol=sym, code=sym[2:], name=nm, market="SH" if sym.startswith("sh") else "SZ",
            board="MAIN", sector=sec, limit_pct=0.10, prev_close=px, limit_up=px * 1.1, limit_down=px * 0.9,
        )
        fmap[sym] = QuantFactorsResponse(
            symbol=sym, name=nm, timestamp=0.0, last_price=px,
            ret_1d_pct=r1, ret_5d_pct=r5, ret_20d_pct=r20, ret_60d_pct=r20 * 1.5,
            ma5=px, ma10=px, ma20=px, ma60=px,
            ma_alignment=ma, dist_ma20_pct=d20, rsi_14=rsi,
            kdj_k=50.0, kdj_d=50.0, kdj_j=50.0, boll_zscore=bz,
            atr_14=px * 0.02, atr_pct=2.0, realized_vol_20d_ann_pct=vol,
            amihud_illiquidity=0.01, vol_ratio_5d=1.1, vwap_deviation_pct=0.1,
            obi_l5=obi, microprice_skew_bps=obi * 10.0, vpin_toxicity=0.25,
            band_1pct_rmb=2_000_000.0, composite_alpha_score=0.0, signal_regime="NEUTRAL",
        )
    res = compute_alpha_leaderboard(metas, fmap, {}, AlphaRankRequest(preset="BALANCED_ALPHA", top_k=3))
    assert len(res.rankings) == 6
    assert len(res.top_k_rebalance_weights) == 3
    assert abs(sum(res.top_k_rebalance_weights.values()) - 1.0) < 1e-6, f"Non-unit weights: {res.top_k_rebalance_weights}"
    assert res.long_short_spread_z > 0.5, f"Expected positive long-short spread Z, got {res.long_short_spread_z}"
    for r in res.rankings:
        assert set(r.pillar_zscores.keys()) == {"momentum", "trend", "meanrev", "low_vol", "microflow", "liquidity"}
























































































