"""Local function-calling protocol for a single, isolated paper competition seat.

The simulator makes no model-provider calls. A client can inspect the schemas
and submit one validated call at a time. Tool names are never evaluated or
forwarded to the general API dispatcher.
"""
from __future__ import annotations

import math
import re

from . import rules as R
from . import views
from .arena import MODEL, _price, _symbol
from .book import BUY, SELL
from .execution import preview
from .research import number

ORDER_KINDS = {
    "LIMIT": "LIMIT", "CP_BEST": "CP_BEST", "OWN_BEST": "OWN_BEST",
    "BEST_5_IOC": "B5_IOC", "BEST_5_LIMIT": "B5_TL", "MARKET_IOC": "IOC", "FOK": "FOK",
}
SYMBOL = {"type": "string", "description": "沪深京 A 股代码，含交易所前缀"}
ORDER_FIELDS = {
    "symbol": SYMBOL,
    "side": {"type": "string", "enum": ["BUY", "SELL"]},
    "quantity": {"type": "integer", "minimum": 1, "maximum": 1000000, "description": "股数"},
    "order_type": {"type": "string", "enum": list(ORDER_KINDS), "default": "LIMIT"},
    "price": {"type": "number", "minimum": 0.01, "description": "仅限价单填写，人民币元，精确到分"},
}
CLIENT_ID = {"type": "string", "pattern": "^[a-zA-Z0-9_.:-]{1,64}$"}
EPOCH = {"type": "integer", "minimum": 1, "description": "从模型账户查询取得的席位轮次"}
TOOLS = {
    "get_market_observation": ("查看公开模拟行情、五档及最近成交", {"symbol": SYMBOL}, ["symbol"]),
    "get_market_breadth": ("查看模拟时钟、指数和涨跌家数", {}, []),
    "get_account": ("查看模型独立模拟账户、持仓和挂单", {}, []),
    "get_orders": ("查看模型席位最近的模拟委托和成交", {}, []),
    "preview_order_liquidity": ("按盘口估算成交和费用，不提交委托", ORDER_FIELDS,
                                ["symbol", "side", "quantity"]),
    "place_order": ("仅向已启用的模型模拟席位提交委托",
                    {**ORDER_FIELDS, "client_order_id": CLIENT_ID, "epoch": EPOCH},
                    ["symbol", "side", "quantity", "client_order_id", "epoch"]),
    "cancel_order": ("仅撤销模型模拟席位的未成交委托",
                     {"order_id": {"type": "integer", "minimum": 1}, "epoch": EPOCH, "client_order_id": CLIENT_ID},
                     ["order_id", "epoch", "client_order_id"]),
}
WRITES = ("place_order", "cancel_order")


def model_name(raw):
    if not isinstance(raw, str) or not re.fullmatch(CLIENT_ID["pattern"], raw):
        raise ValueError("标识须为 1 至 64 位字母、数字或 . _ : -")
    return raw


def schemas(eng, owner=None):
    arena = eng.arena
    writable = bool(arena and arena.model_id and arena.bots[MODEL].enabled and
                    (not owner or owner == arena.model_id))
    tools = [{"type": "function",
              "function": {"name": name, "description": desc,
                           "parameters": {"type": "object", "properties": fields,
                                          "required": required, "additionalProperties": False}}}
             for name, (desc, fields, required) in TOOLS.items() if writable or name not in WRITES]
    return {"protocol": "openai_function_calling_v1", "simulation_only": True,
            "account": "arena_model", "write_enabled": writable, "tools": tools,
            "observation_endpoint": "/api/v1/agent/observation/{symbol}",
            "execute_endpoint": "/api/v1/agent/execute", "ws_stream_endpoint": "/ws"}


def _market(eng, raw):
    sym = _symbol(eng, raw)
    if sym not in eng.markets:
        raise ValueError("该标的尚未进入完整撮合，请先在模拟器打开该股或设为模型指定标的")
    return eng.markets[sym]


def observation(eng, raw):
    m = _market(eng, raw)
    q = views.quote(eng, m.sym, 5)
    # Never expose private share queues, order owners or the human's account.
    def depth(side):
        if q["auction"] or m.phase != "CONTINUOUS":
            return []
        return [{"price": price/100, "volume": qty} for price, qty, _ in m.book.depth(side, 5)]
    bids, asks = depth(BUY), depth(SELL)
    return {"symbol": m.sym, "name": m.spec.name, "date": eng.date, "time": R.clock_str(eng.t),
            "phase": m.phase, "board": m.spec.board, "price": q["price"], "pct": q["pct"],
            "summary_text": f"模拟行情 {m.spec.name} {R.clock_str(eng.t)} 最新价 {q['price']:.2f} 元",
            "orderbook": {"bids": bids, "asks": asks, "volume_unit": "shares", "auction": q["auction"]},
            "recent_ticks": views.ticks(eng, m.sym, 20), "tick_volume_unit": "lots",
            "order_types": [key for key, v in ORDER_KINDS.items() if v in q["order_types"]],
            "limit_down": m.dn/100, "limit_up": m.up/100}


def _ledger(eng, bot):
    positions = [{"symbol": sym, "qty": h.total, "sellable": h.sellable,
                  "locked": h.new, "frozen": h.frozen, "average_cost": round(h.avg_cost(), 4),
                  "price": _price(eng, sym)} for sym, h in bot.acct.holdings.items() if h.total]
    return {**bot.status(eng), "available_cash": round(bot.acct.free_cash, 2),
            "frozen_cash": round(bot.acct.frozen_cash, 2), "positions": positions,
            "open_orders": [dict(bot.orders[o]) for o in bot.live]}


def _parse_order(eng, bot, args):
    m = _market(eng, args["symbol"])
    direction = args["side"]
    qty = args["quantity"]
    k = args.get("order_type", "LIMIT")
    if type(qty) is not int or not 1 <= qty <= 1_000_000 or direction not in ("BUY", "SELL"):
        raise ValueError("委托方向或数量无效")
    if not isinstance(k, str) or k not in ORDER_KINDS:
        raise ValueError("未知委托类型")
    price = args.get("price")
    if k == "LIMIT":
        if type(price) not in (float, int) or not 0 < price <= 1e8 or not math.isfinite(price):
            raise ValueError("限价单需要有效的委托价")
    elif price is not None:
        raise ValueError("非限价单不接受自定义价格")
    if bot.focus and bot.focus != m.sym:
        raise ValueError("委托不符合模型指定标的")
    kind = ORDER_KINDS[k]
    est = preview(eng, m, {"side": direction, "type": kind, "price": price, "qty": qty}, participant=bot)
    return m, kind, est


def _execute(eng, arena, owner, name, args):
    bot = arena.bots[MODEL]
    if name == "get_market_observation":
        return observation(eng, args["symbol"])
    if name == "get_market_breadth":
        return {"status": views.status(eng), "breadth": views.breadth(eng)}
    if arena.model_id and arena.model_id != owner:
        raise ValueError("标识与当前模型席位不一致")
    if name == "get_account":
        return _ledger(eng, bot)
    if name == "get_orders":
        return {"orders": [dict(r) for r in reversed(list(bot.orders.values())[-100:])],
                "fills": [dict(f) for f in reversed(bot.fills)]}
    if name == "preview_order_liquidity":
        _, _, est = _parse_order(eng, bot, args)
        return {**est, "requested_qty": est["qty"], "immediate_fill_qty": est["available"],
                "est_avg_fill_price": est["avg"], "est_slippage_bps": est["slippage"],
                "liquidity_warning": est["note"]}

    if name not in WRITES or not arena.model_id or arena.model_id != owner:
        raise ValueError("未开放模型模拟交易")
    if type(args["epoch"]) is not int or args["epoch"] != bot.epoch:
        raise ValueError("模型席位已重置，请重新读取账户")
    key = model_name(args["client_order_id"])
    old = bot.requests.get(key)
    if old is not None:
        if old["tool"] != name or old["arguments"] != args:
            raise ValueError("同一请求标识不能用于不同委托")
        return {**old["result"], "replayed": True}
    if not bot.enabled or bot.stopped:
        raise ValueError("模型席位已暂停或熔断")
    if len(bot.requests) >= 4096:
        raise ValueError("本轮模型操作达到 4096 次，请结束本轮后重置席位")
    if name == "cancel_order":
        oid = args["order_id"]
        if type(oid) is not int or oid <= 0:
            raise ValueError("委托编号无效")
        result = bot.cancel(eng, oid)
    else:
        m, kind, est = _parse_order(eng, bot, args)
        side = BUY if args["side"] == "BUY" else SELL
        result = bot.submit_order(eng, m, side, round(est["price"]*100), est["qty"], kind)
    # Cache a separate acknowledgement. Later fills must not change the response to a retry.
    bot.requests[key] = {"tool": name, "arguments": dict(args), "result": dict(result)}
    return {**result, "replayed": False}


def request(eng, body):
    action = str(body.get("action", "tools"))
    if action == "tools":
        return schemas(eng, body.get("model_id"))
    if action == "observation":
        return observation(eng, body.get("symbol"))
    if action == "logs":
        limit = number(body, "limit", 80, 1, 250, integer=True)
        return {"logs": list(reversed(eng.arena.model_log))[:limit] if eng.arena else []}
    if action != "execute":
        raise ValueError("未知模型操作")
    owner = model_name(body.get("model_id", "python-model"))
    name, args = body.get("tool_name"), body.get("arguments", {})
    if not isinstance(name, str) or name not in TOOLS or not isinstance(args, dict):
        raise ValueError("工具名称或参数格式无效")
    _, fields, required = TOOLS[name]
    if not set(args) <= set(fields) or not set(required) <= set(args):
        raise ValueError("工具参数缺失或包含未声明字段")
    arena = eng.get_arena()
    record = {"date": eng.date, "time": R.clock_str(eng.t), "model_id": owner, "tool_name": name}
    try:
        result = _execute(eng, arena, owner, name, args)
    except ValueError:
        arena.model_log.append({**record, "ok": False})
        raise
    arena.model_log.append({**record, "ok": True, "order_id": result.get("order_id"),
                            "replayed": result.get("replayed", False)})
    return {"ok": True, "simulation_only": True, "model_id": owner, "tool_name": name, "result": result}
