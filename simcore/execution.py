"""Read-only order estimates and watchlist data shared by local and browser terminals."""
from __future__ import annotations

import math

from . import rules as R
from .book import BUY, SELL
from .views import market_table


def desk_list(eng, board, offset):
    # Never promote every watchlist member just to render a sparkline.
    sort = "order" if board in ("watch", "hold") else "pct"
    table = market_table(eng, board, sort, True, max(0, offset), 50)
    wm = eng.l0
    for row in table["rows"]:
        sym = row["symbol"]
        m = eng.markets.get(sym)
        if m:
            prices = [b["close"] for b in m.history[-24:]]
            row["price"] = m.last_or_prev() / 100
            row["pct"] = round((m.last_or_prev() / m.prev_close - 1) * 100, 2)
            row["series"] = prices + [row["price"]]
        elif wm is not None and sym in wm.index:
            i = wm.index[sym]
            prices = [float(p) for p in wm.mp[i] if math.isfinite(p)]
            row["series"] = prices[-24:] + [row["price"]]
    return table


def preview(eng, m, args, *, participant=None):
    """Walk at most ten displayed levels. Never reserve funds, cancel, or submit."""
    direction = str(args.get("side", "BUY")).upper()
    kind = str(args.get("type", "LIMIT")).upper()
    if direction not in ("BUY", "SELL") or kind not in R.allowed_order_types(m.spec.exchange):
        raise ValueError("请检查买卖方向和委托类型")
    side = BUY if direction == "BUY" else SELL
    qty = int(str(args.get("qty") or 0))
    raw = float(args.get("price") or 0)
    if not math.isfinite(raw) or (kind == "LIMIT" and (raw <= 0 or abs(raw * 100 - round(raw * 100)) > 1e-6)):
        raise ValueError("请填写有效价格，精确到分")
    account = eng.user if participant is None else participant.acct
    h = account.holdings.get(m.sym)
    err = m._phase_accepts() or R.validate_qty(m.spec.board, m.spec.exchange, side, qty,
                                               h.sellable if h else 0, kind != "LIMIT")
    if err:
        raise ValueError(err)
    continuous = m.phase == "CONTINUOUS"
    if not continuous and kind != "LIMIT":
        raise ValueError("非连续竞价时段只接受限价单")
    book = m.book
    best = book.best(-side)
    lo, hi = R.price_cage(side, m.spec.board, book.best_bid(), book.best_ask(), m.last, m.prev_close)
    if kind == "LIMIT":
        limit = round(raw * 100)
    elif kind == "CP_BEST":
        limit = best
    elif kind == "OWN_BEST":
        limit = book.best(side)
    else:
        limit = min(hi, m.up) if side == BUY else max(lo, m.dn)
    if limit is None or (kind != "LIMIT" and kind != "OWN_BEST" and best is None):
        raise ValueError("所选委托方式暂无可用报价")
    if not m.dn <= limit <= m.up:
        raise ValueError(f"价格范围 {m.dn / 100:.2f} – {m.up / 100:.2f}")
    waiting = continuous and kind == "LIMIT" and not lo <= limit <= hi
    if waiting and m.spec.exchange != "SZ":
        raise ValueError(f"有效价格范围 {max(m.dn, lo) / 100:.2f} – {min(m.up, hi) / 100:.2f}")
    fx = m.fx_rate
    agent = eng.user_agents[m.sym] if participant is None else participant
    amount = qty * limit * fx / 100
    reserve = amount * 1.0005 + (fx if m.is_us else agent.fees.commission_min)
    if side == BUY and reserve > account.free_cash + 1e-6:
        raise ValueError("可用资金不足，已计入费用预留")
    if participant is not None and side == BUY and qty > participant.capacity(eng, m, limit):
        raise ValueError("超过参赛账户单股仓位上限")
    levels = 5 if kind in ("B5_IOC", "B5_TL") else 10
    taken = cost = 0
    taxes = 0.0
    touched = 0
    if continuous and not waiting:
        for px, _, _ in book.depth(-side, levels):
            if side * (px - limit) > 0 or taken == qty:
                break
            before = taken
            for order in book.levels[-side][px]:
                if order.owner == account.aid:
                    continue
                n = min(qty - taken, order.rem)
                taken += n
                cost += n * px
                _, stamp, transfer = agent.fees.calc(side, n * px * fx / 100, is_us=m.is_us)
                taxes += stamp + transfer
                if taken == qty:
                    break
            touched += taken > before
    note = ""
    if not continuous:
        note = "竞价或暂存，等待撮合"
    elif waiting:
        note = "超出价格笼子，深市暂存"
    elif taken < qty:
        note = "余量挂单等待" if kind in ("LIMIT", "CP_BEST", "OWN_BEST") or (kind == "B5_TL" and taken) else "余量自动撤销"
        if kind == "FOK":
            if book.available_to(side, limit, exclude_owner=account.aid) < qty:
                taken = cost = touched = taxes = 0
                note = "深度不足，整单撤销"
            else:
                note = "超出可见十档，未展示部分不估算"
        elif levels == 10 and touched >= 10:
            note = "仅估算可见十档"
    average = cost / taken if taken else None
    notional = cost * fx / 100
    commission = (max(fx if m.is_us else agent.fees.commission_min,
                      round(notional * (0.0002 if m.is_us else agent.fees.commission_rate), 2))
                  if taken else 0)
    return {"symbol": m.sym, "role": eng.active_role if participant is None else participant.key,
            "qty": qty, "side": direction,
            "price": limit / 100, "available": taken, "levels": touched, "note": note,
            "avg": round(average / 100, 4) if average else None,
            "slippage": round(side * (average / best - 1) * 10000, 2) if average and best else None,
            "fees": round(commission + taxes, 2), "notional": round(notional, 2),
            "reserve": round(reserve, 2) if side == BUY else 0}
