import asyncio
import json

from backend.engine.manager import MarketManager
from backend.engine.rules import is_market_index_symbol
from backend.models import OrderStatus, OrderType, PlaceOrderRequest, ScreenerRequest, Side


def test_is_market_index_symbol_classification():
    # Benchmark indices across SSE/SZSE/BSE
    for sym, nm in [
        ("sh000001", "上证指数"),
        ("sh000300", "沪深300"),
        ("sh000688", "科创50"),
        ("sz399001", "深证成指"),
        ("sz399006", "创业板指"),
        ("bj899050", "北证50"),
    ]:
        assert is_market_index_symbol(sym, nm) is True, f"{sym} ({nm}) should be classified as index"

    # Real tradable A-share stocks across all boards (note sz000001 is Ping An Bank, NOT an index!)
    for sym, nm in [
        ("sz000001", "平安银行"),
        ("sh600519", "贵州茅台"),
        ("sz300750", "宁德时代"),
        ("sh688981", "中芯国际"),
        ("sz002024", "ST易购"),
        ("sz300027", "ST华谊"),
    ]:
        assert is_market_index_symbol(sym, nm) is False, f"{sym} ({nm}) must remain tradable stock"


def test_index_never_leaks_into_watchlist_screener_breadth_or_orders(tmp_path):
    """Regression for Iter 208: sh000001 must never pollute watchlist/screener/breadth or accept orders!"""
    wl_path = tmp_path / "watchlist.json"
    wl_path.write_text(json.dumps({"custom_symbols": ["sh000001", "sz399006", "sh600519"]}), encoding="utf-8")

    mgr = MarketManager(persist_path=tmp_path / "state.json")
    mgr._save_state = lambda *a, **kw: None  # type: ignore[method-assign]

    # 1. Previously persisted index symbols are stripped on load
    assert "sh000001" not in mgr._load_saved_custom_symbols()
    assert "sz399006" not in mgr._load_saved_custom_symbols()

    # 2. Registering an index metadata does NOT append it to self.watchlist
    mgr._register_stock_sync("sh000001", "上证指数", 3620.0)
    assert "sh000001" in mgr.metas
    assert "sh000001" not in mgr.watchlist

    # 3. Even if forcibly injected into watchlist, watchlist summary & screener exclude it
    mgr.watchlist.append("sh000001")
    wl_syms = [r["symbol"] for r in mgr.get_watchlist_summary()]
    assert "sh000001" not in wl_syms

    scr = asyncio.run(mgr.run_screener_async(ScreenerRequest(limit=50)))
    assert all(h.symbol != "sh000001" for h in scr.hits)
    mgr.watchlist.remove("sh000001")

    # 4. Preview & place_order reject benchmark market indices cleanly
    req = PlaceOrderRequest(symbol="sh000001", side=Side.BUY, order_type=OrderType.LIMIT, price=3620.0, quantity=100)
    pv = mgr.preview_order(req)
    assert pv.can_submit is False
    assert "指数" in pv.reject_reason

    ord_rec = asyncio.run(mgr.place_order(req))
    assert ord_rec.status == OrderStatus.REJECTED
    assert "指数" in ord_rec.reject_reason
