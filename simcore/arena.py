"""Optional A-share competition. Every entrant uses the engine's real simulation book.

No participant is inserted into a stock's agent list: it has one ledger across
symbols, one clock, and exactly one day roll. Only actual fills change the ledger.
"""
from __future__ import annotations

import random
from collections import deque

from . import rules as R
from .agents import Agent, round_lots
from .book import BUY, SELL
from .research import flag, number

# Legacy ids are stable. Scores, cutoffs, budgets and pacing are simulation
# assumptions. No accounts, hidden agent states, future bars or real broker APIs.
STRATEGIES = {
    "lob_mm": ("盘口感知做市", "五档深度与价差", 12, "Q"),
    "hotmoney_mom": ("游资打板动量", "短期动量与主动成交", 20, "H"),
    "value_meanrev": ("均价回归", "日内均价偏离与企稳", 45, "I"),
    "microprice_mm": ("微价量化做市", "最优档微价与交易方向", 10, "Q"),
    "hot_board_relay": ("游资情绪接力", "板块共振与相对强度", 30, "H"),
    "mainforce_shadow": ("主力跟庄猎手", "量价背离与异常挂单过滤", 25, "H"),
}
MODEL = "model"
SEATS = {**STRATEGIES, MODEL: ("外部模型", "独立模拟账户", 0, "Q")}
START_CASH = 1_000_000.0
OPEN = ("已报", "部成", "暂存")


def _clock(eng):
    return eng.day_index * R.DAY_END + eng.t


def _symbol(eng, value):
    sym = R.normalize_symbol(str(value or ""))
    if R.is_us_symbol(sym) or not eng.in_market(sym):
        raise ValueError("竞技场只支持当前模拟市场中的 A 股")
    return sym


def _price(eng, sym):
    market = eng.markets.get(sym)
    if market:
        return market.last_or_prev() / 100
    return float(eng.l0.last[eng.l0.index[sym]])


class Contestant(Agent):
    fees = R.Fees()

    def __init__(self, key, epoch=1):
        self.key = key
        self.epoch = epoch
        self.name, self.style, self.interval, self.cls = SEATS[key]
        super().__init__(self.cls + ".arena." + key, START_CASH, random.Random(key))
        self.enabled = False
        self.focus = None
        self.aggression = 1.0
        self.cap = 35.0
        self.next_at = -1.0
        self.peak = self.day_start = START_CASH
        self.max_dd = 0.0
        self.stopped = ""
        self.last_signal = "未启用"
        self.last_time = ""
        self.n_fills = self.wins = self.closed = 0
        self.slip = self.turnover = 0.0
        self.pending = None
        self.orders = {}
        self.recent = deque(maxlen=120)
        self.fills = deque(maxlen=200)
        self.requests = {}
        self.round_pnl = {}

    def equity(self, eng):
        return self.acct.cash + sum(h.total * _price(eng, s)
                                    for s, h in self.acct.holdings.items() if h.total)

    def mark(self, eng):
        eq = self.equity(eng)
        self.peak = max(self.peak, eq)
        drawdown = 1 - eq / self.peak
        self.max_dd = max(self.max_dd, drawdown)
        if not self.stopped:
            if drawdown >= 0.15:
                self.stopped = "累计回撤达到 15%"
            elif eq <= self.day_start * 0.95:
                self.stopped = "当日亏损达到 5%"
        if self.stopped:
            self.enabled = False
            self.cancel_pending(eng)
            self.last_signal = self.stopped

    def on_accept(self, order):
        super().on_accept(order)
        self.orders[order.oid] = {**self.pending, "order_id": order.oid,
                                  "filled": 0, "status": "已报", "amount": 0.0, "fee": 0.0}

    def on_done(self, order, reason):
        super().on_done(order, reason)
        rec = self.orders.get(order.oid)
        if rec is not None:
            rec["status"] = ("已成" if rec["filled"] == rec["quantity"] else
                             "部撤" if rec["filled"] else "已撤")
            rec["end_reason"] = reason

    def on_cage_release(self, order):
        self.orders[order.oid]["status"] = "已报"

    def settle_buy(self, owner, sym, qty, px, fee, reserved):
        super().settle_buy(owner, sym, qty, px, fee, reserved)
        self._settled = (fee, 0.0)

    def settle_sell(self, owner, sym, qty, px, fee):
        pnl = self.acct.settle_sell(sym, qty, px, fee)
        self._settled = (fee, pnl)
        self.round_pnl[sym] = self.round_pnl.get(sym, 0.0) + pnl
        if not self.acct.h(sym).total:
            self.closed += 1
            self.wins += int(self.round_pnl.pop(sym) > 0)

    def on_fill(self, order, qty, price, m):
        r = self.orders[order.oid]
        fee, pnl = self._settled
        value = price * qty / 100
        r["amount"] = round(r["amount"] + value, 2)
        r["fee"] = round(r["fee"] + fee, 2)
        r["filled"] += qty
        r["avg_price"] = round(r["amount"] / r["filled"], 4)
        r["status"] = "已成" if r["filled"] == r["quantity"] else "部成"
        self.n_fills += 1
        mid = r["arrival_mid"]
        self.slip += order.side * (price / 100 - mid) * qty
        self.turnover += mid * qty
        self.fills.append({"order_id": order.oid, "date": m.date, "time": R.clock_str(m.t),
                           "symbol": m.sym, "qty": qty, "side": r["side"], "price": price / 100,
                           "fee": round(fee, 2), "realized": round(pnl, 2)})

    def cancel(self, eng, oid):
        rec = self.orders.get(oid)
        if rec is None or oid not in self.live:
            raise ValueError("该参赛账户没有这笔可撤委托")
        m = eng.markets.get(rec["symbol"])
        if not m or not m.cancel(oid):
            raise ValueError("当前阶段不可撤单")
        self.recent.append(_clock(eng))
        return dict(rec)

    def cancel_pending(self, eng, age=0):
        for oid, order in list(self.live.items()):
            if eng.t - order.ts >= age:
                try:
                    self.cancel(eng, oid)
                except ValueError:
                    # Uncancellable auctions are settled normally. Do not release
                    # a reservation or reset the ledger underneath a live order.
                    continue
        return len(self.live)

    def capacity(self, eng, m, limit):
        h = self.acct.holdings.get(m.sym)
        marked = h.total * max(m.last_or_prev(), limit) / 100 if h else 0.0
        outstanding = sum(o.rem * o.price / 100 for oid, o in self.live.items()
                          if o.side == BUY and self.orders[oid]["symbol"] == m.sym)
        cap = self.equity(eng) * self.cap / 100 - marked - outstanding
        budget = (self.acct.free_cash - self.fees.commission_min) / 1.0005
        return round_lots(m.spec.board, max(0, min(cap, budget)) * 100 / limit)

    def submit_order(self, eng, m, side, price, qty, kind="LIMIT"):
        if not self.enabled or self.stopped:
            raise ValueError("参赛账户未启用或已熔断")
        if self.focus and self.focus != m.sym:
            raise ValueError("委托不符合指定标的")
        if m.is_us or m.phase != "CONTINUOUS" or m._phase_accepts():
            raise ValueError("当前仅支持连续竞价中的 A 股")
        if price < m.dn or price > m.up:
            raise ValueError("委托价超出当日涨跌幅范围")
        now = _clock(eng)
        if len(self.recent) == self.recent.maxlen and now - self.recent[0] < 60:
            raise ValueError("近一分钟申报和撤单已达 120 笔")
        if len(self.live) >= 20:
            raise ValueError("最多同时保留 20 笔挂单")
        if side == BUY and qty > self.capacity(eng, m, price):
            raise ValueError("资金或单股仓位额度不足，已计入未成交挂单")
        # Install metadata before submitting: the matching engine can settle
        # multiple fills and complete this order before submit() returns.
        meta = {"symbol": m.sym, "side": "BUY" if side == BUY else "SELL", "order_type": kind,
                        "date": eng.date, "time": R.clock_str(eng.t), "quantity": qty,
                        "price": price / 100, "arrival_mid": m.mid_c() / 100}
        self.pending = meta
        self.recent.append(now)
        try:
            result = m.submit(self, self.aid, self.cls, side, kind, price, qty, "arena", validate_lots=True)
        finally:
            self.pending = None
        if not result.get("ok"):
            raise ValueError(result.get("err", "委托未受理"))
        order = result["order"]
        if order.oid not in self.orders:
            # FOK can expire before the exchange sends an acceptance callback.
            self.orders[order.oid] = {**meta, "order_id": order.oid, "status": "已撤", "filled": 0,
                                      "amount": 0.0, "fee": 0.0, "end_reason": result.get("msg", "未成交")}
        if order in m.cage_pending:
            self.orders[order.oid]["status"] = "暂存"
        self.last_time = R.clock_str(eng.t)
        if len(self.orders) > 600:
            for oid in list(self.orders):
                if oid not in self.live:
                    del self.orders[oid]
                if len(self.orders) <= 500:
                    break
        return dict(self.orders[order.oid])

    def status(self, eng):
        equity = self.equity(eng)
        return {"bot_id": self.key, "name": self.name, "style_tag": self.style, "is_human": False,
                "enabled": self.enabled, "epoch": self.epoch, "initial_cash": START_CASH,
                "total_equity": round(equity, 2), "total_pnl": round(equity - START_CASH, 2),
                "total_pnl_pct": round((equity / START_CASH - 1) * 100, 4),
                "realized_pnl": round(self.acct.realized_pnl, 2), "max_drawdown_pct": round(100*self.max_dd, 4),
                "win_rate_pct": round(self.wins / self.closed * 100, 2) if self.closed else None,
                "trade_count": self.n_fills, "closed_positions": self.closed,
                "avg_slippage_bps": round(10000 * self.slip / self.turnover, 3) if self.turnover else None,
                "total_fees_paid": round(self.acct.fees_paid, 2), "active_orders": len(self.live),
                "last_signal": self.last_signal, "last_action_time": self.last_time,
                "aggressiveness": self.aggression, "max_position_pct": self.cap,
                "focus_symbol": self.focus, "stop_reason": self.stopped}


def _features(m):
    """Indicators from public quotes and executions only."""
    bid, ask = m.book.best_bid(), m.book.best_ask()
    if not bid or not ask or m.phase != "CONTINUOUS" or m._phase_accepts():
        return None
    spread = max(1, ask - bid)
    imb = m.imbalance(5, credible=False)
    flow = m.trade_flow_imbalance(60)
    mid = (ask + bid) / 2
    qb, qa = m.book.qty_at(BUY, bid), m.book.qty_at(SELL, ask)
    micro = (ask * qb + bid * qa) / max(1, qb + qa)
    return {"bid": bid, "ask": ask, "book": imb, "flow": flow, "spread": spread,
            "micro": (micro - mid) / spread * 2, "move": m.ret_over(300) * 100,
            "day": m.day_return() * 100, "discount": (m.vwap() * 100 / mid - 1) * 100,
            "volume": m.volume, "sector": m.spec.sector}


def _score(key, f, sector):
    # Comparable only within the same strategy. Scale here is not a probability.
    obi, flow, move = f["book"], f["flow"], f["move"]
    if key == "lob_mm":
        return 0.65*obi + 0.35*flow - 0.025*max(0, f["spread"]-2)
    if key == "hotmoney_mom":
        return 0.55*move + 0.1*f["day"] + 0.35*flow
    if key == "value_meanrev":
        return f["discount"] + 0.25*flow - max(0.0, -move)
    if key == "microprice_mm":
        return 0.65*f["micro"] + 0.35*obi - 0.18*abs(flow)
    if key == "hot_board_relay":
        return 0.20*sector + 0.15*(f["day"]-sector) + 0.4*move + 0.25*flow
    # Accumulation proxy: aggressive sales absorbed near VWAP rather than
    # following a large unconfirmed bid. Avoid chasing a sharp run-up.
    return 0.40*obi - 0.50*flow - abs(move) * 0.55 - 0.3*abs(f["discount"])


class Arena:
    def __init__(self):
        self.bots = {k: Contestant(k) for k in SEATS}
        self.history = deque(maxlen=240)
        self.last_sample = -1e9
        self.last_tick = -1e9
        self.last_manual = -1e9
        self.started = False
        self.offset = 0
        self.model_id = None
        self.model_log = deque(maxlen=250)

    def needs_quotes(self, eng, sym):
        for bot in self.bots.values():
            h = bot.acct.holdings.get(sym)
            if (h and h.total) or any(bot.orders[oid]["symbol"] == sym for oid in bot.live):
                return True
            if bot.enabled and bot.focus == sym:
                return True
        # Keep a bounded basket active during fast-forward.
        return (any(b.enabled and not b.focus and b.key != MODEL for b in self.bots.values())
                and sym in self.basket(eng))

    @staticmethod
    def basket(eng):
        names = [s for s in eng.watchlist if s in eng.markets and not eng.markets[s].is_us]
        if not names:
            names = [s for s, m in eng.markets.items() if not m.is_us]
        return list(dict.fromkeys(names))[:8]

    def _human(self, prof):
        eq = prof.equity()
        pnl = prof.statement.profit(eq)
        return {"bot_id": "human", "name": "当前模拟账户", "is_human": True,
                "role": prof.role_id, "total_equity": round(eq, 2), "total_pnl": round(pnl, 2),
                "total_pnl_pct": round(100*pnl/max(1, prof.statement.basis), 4),
                "total_fees_paid": round(prof.account.fees_paid, 2)}

    def snapshot(self, eng):
        rows = [self._human(eng.prof)] + [b.status(eng) for b in self.bots.values()
                                         if b.key != MODEL or self.model_id]
        rows.sort(key=lambda x: -x["total_pnl_pct"])
        return {"any_enabled": any(b.enabled for b in self.bots.values()), "bots": rows,
                "date": eng.date, "time": R.clock_str(eng.t), "basket": self.basket(eng),
                "note": "按各账户自开立或重置以来的收益率排序，各自起点可能不同。"}

    def _sample(self, eng):
        rows = self.snapshot(eng)["bots"]
        now = _clock(eng)
        point = {"date": eng.date, "time_str": R.clock_str(eng.t), "timestamp": now,
                 "role": eng.active_role, "equities": {r["bot_id"]: r["total_equity"] for r in rows},
                 "pnl_pcts": {r["bot_id"]: r["total_pnl_pct"] for r in rows},
                 "epochs": {r["bot_id"]: r["epoch"] for r in rows if not r.get("is_human")}}
        if self.history and self.last_sample == now and self.history[-1]["role"] == eng.active_role:
            self.history.pop()
        self.history.append(point)
        self.last_sample = now

    def end_of_day(self, eng):
        for bot in self.bots.values():
            # StockMarket has expired the books. Never reset cash while an
            # exchange order still owns a reservation.
            bot.mark(eng)
            if not bot.live:
                bot.acct.roll_day()
            bot.recent.clear()
            bot.next_at = -1
            bot.day_start = bot.equity(eng)
            if bot.stopped == "当日亏损达到 5%":
                bot.stopped = ""  # explicit re-enable required
        if self.started:
            self._sample(eng)

    def _decide(self, eng, bot, basket):
        bot.cancel_pending(eng, age=8)
        if bot.live:
            bot.last_signal = "等待已有委托成交或撤销"
            return
        holdings = [s for s, h in bot.acct.holdings.items() if h.total]
        symbols = [bot.focus] if bot.focus else list(dict.fromkeys(basket + holdings))
        quotes = {}
        for sym in symbols:
            m = eng.markets.get(sym)
            if m:
                f = _features(m)
                if f:
                    quotes[sym] = f
        best = None
        for sym, f in quotes.items():
            m = eng.markets[sym]
            sector = [q["day"] for q in quotes.values() if q["sector"] == f["sector"]]
            score = _score(bot.key, f, sum(sector) / len(sector))
            h = bot.acct.holdings.get(sym)
            passive = bot.key in ("lob_mm", "microprice_mm")
            if h and h.total:
                if h.sellable <= 0:
                    continue
                change = m.last_or_prev() / max(1.0, h.avg_cost()*100) - 1
                if change > -0.03 and change < 0.045 and score >= -0.12:
                    continue
                side = SELL
                price = f["ask"] if passive and change > -0.03 else f["bid"]
                qty = min(h.sellable, R.max_order_qty(m.spec.board, m.spec.exchange, False))
                priority = 1000 + abs(score)
            else:
                if len(holdings) >= 5 or not f["volume"] or score < 0.12 / bot.aggression:
                    continue
                if bot.key == "mainforce_shadow" and f["book"] > 0.8 and f["flow"] < -0.5:
                    continue
                side = BUY
                price = f["bid"] if passive else f["ask"]
                size = min(START_CASH * 0.16 * bot.aggression * 100 / price,
                           bot.capacity(eng, m, price), R.max_order_qty(m.spec.board, m.spec.exchange, False))
                qty = round_lots(m.spec.board, size)
                priority = score
            if qty and (best is None or priority > best[0]):
                best = (priority, m, side, price, qty)
        if not best:
            bot.last_signal = "等待入场或可卖条件" if quotes else "暂无连续双边报价"
            return
        _, market, side, price, qty = best
        try:
            r = bot.submit_order(eng, market, side, price, qty)
            bot.last_signal = ("买入" if side == BUY else "卖出") + "申报 · " + r["status"]
        except ValueError as exc:
            bot.last_signal = "委托未受理：" + str(exc)

    def step(self, eng, force=False):
        if not self.started:
            return
        now = _clock(eng)
        if now - self.last_tick < 1 and not force:
            return
        self.last_tick = now
        basket = self.basket(eng)
        keys = list(STRATEGIES)
        keys = keys[self.offset:] + keys[:self.offset]
        ran = False
        for k in keys + [MODEL]:
            bot = self.bots[k]
            if bot.enabled or bot.live or bot.acct.holdings:
                bot.mark(eng)
            if not bot.enabled:
                if bot.live:
                    bot.cancel_pending(eng)
                continue
            if k == MODEL or R.phase(eng.t) != "CONTINUOUS":
                continue
            if force or now >= bot.next_at:
                bot.next_at = now + bot.interval / bot.aggression
                self._decide(eng, bot, basket)
                ran = True
        if ran:
            self.offset = (self.offset + 1) % len(keys)
        if force or now - self.last_sample >= 60:
            self._sample(eng)

    def command(self, eng, args):
        action = str(args.get("action", "status"))
        if action == "status":
            return self.snapshot(eng)
        if action == "history":
            return {"points": [p for p in self.history if p["role"] == eng.active_role]}
        if action == "step":
            if R.phase(eng.t) != "CONTINUOUS":
                raise ValueError("手动决策仅适用于连续竞价")
            if _clock(eng) - self.last_manual < 1:
                raise ValueError("同一模拟秒内只能执行一轮")
            self.last_manual = _clock(eng)
            self.step(eng, force=True)
            return self.snapshot(eng)
        if action not in ("config", "toggle", "reset"):
            raise ValueError("未知竞技场操作")
        key = str(args.get("bot_id", "all"))
        if key == "all" and action != "config":
            targets = [self.bots[k] for k in STRATEGIES]
        elif key in SEATS:
            targets = [self.bots[key]]
        else:
            raise ValueError("未知参赛策略")
        if action == "reset":
            if any(b.live and any(eng.markets[b.orders[oid]["symbol"]].phase != "CONTINUOUS"
                                  for oid in b.live) for b in targets):
                raise ValueError("仍有不可撤单的委托，请等待交易阶段切换")
            for bot in targets:
                if bot.cancel_pending(eng):
                    raise ValueError("存在未撤委托，未重置账户")
            for bot in targets:
                self.bots[bot.key] = Contestant(bot.key, bot.epoch + 1)
                if bot.key == MODEL:
                    self.model_id = None
                    self.model_log.clear()
            self._sample(eng)
            return self.snapshot(eng)

        focus = args.get("focus_symbol", args.get("symbol"))
        sym = _symbol(eng, focus) if focus else None
        if action == "config":
            bot = targets[0]
            factor = number(args, "aggressiveness", bot.aggression, .3, 2.5)
            cap = number(args, "max_position_pct", bot.cap, 10, 95)
            enabled = bot.enabled
        else:
            if "enabled" not in args:
                raise ValueError("需要指定 enabled")
            enabled = flag(args, "enabled")
            if enabled and any(b.stopped for b in targets):
                raise ValueError("存在已熔断的参赛账户，请检查账户状态")
            if key == MODEL and enabled:
                from .model_tools import model_name
                owner = model_name(args.get("model_id"))
                if self.model_id and self.model_id != owner:
                    raise ValueError("已绑定其他模型，请先重置模型席位")
        if sym and enabled and sym not in eng.markets and eng.ensure_l1(sym) is None:
            raise ValueError("无法加载标的盘口")
        if key == MODEL and action == "toggle" and enabled:
            self.model_id = owner
        for bot in targets:
            if focus is not None:
                bot.focus = sym
            if action == "config":
                bot.cap, bot.aggression = cap, factor
            else:
                if enabled and bot.focus and bot.focus not in eng.markets:
                    eng.ensure_l1(bot.focus)
                bot.enabled = enabled
                bot.next_at = -1
                if not enabled:
                    bot.cancel_pending(eng)
                    bot.last_signal = "已暂停，仍有待撤委托" if bot.live else "已暂停"
                else:
                    self.started = True
                    bot.last_signal = "已启用，等待决策"
        self._sample(eng)
        return self.snapshot(eng)
