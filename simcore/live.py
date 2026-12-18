"""实盘模式（旧版 LIVE 接回）：用真实五档行情做纸面交易。

* 行情：腾讯 qt.gtimg.cn 实时五档（本地服务器直接请求；网页版由页面用 <script> 加载后
  把原始文本交给这里解析，避开跨域限制）。
* 成交：限价单与真实盘口逐档撮合；同一份行情快照里已经被你吃掉的数量在本地扣减，
  不会重复成交（真实市场不会因为你的单子改变，这是纸面交易的边界）；
  没成交的部分挂着，等之后的行情价格穿越再成交。
* 规则：T+1 按真实交易日滚动；涨跌停价取行情里的交易所价格；数量规则、费用与模拟盘一致。
* 账户：独立的“实盘模拟账户”，不与 6 个身份账户混用。
"""
from __future__ import annotations

import time
import urllib.request
from typing import TYPE_CHECKING, Any, Optional

from . import rules as R
from .accounts import Account
from .book import BUY, SELL
from .rules import Fees

if TYPE_CHECKING:
    from .engine import SimEngine

QT_URL = "https://qt.gtimg.cn/q="
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
FRESH_SEC = 3.0
SESSIONS = (("093000", "113000"), ("130000", "145700"))


def _f(x: str, d: float = 0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def parse_qt(text: str) -> dict[str, dict[str, Any]]:
    """Parse `v_sh600519="1~贵州茅台~600519~..."` lines (腾讯行情) into quote dicts."""
    out: dict[str, dict[str, Any]] = {}
    for line in text.split(";"):
        line = line.strip()
        if not line.startswith("v_") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        sym = key[2:].strip()
        p = val.strip().strip('"').split("~")
        if len(p) < 35:
            continue
        last, pc = _f(p[3]), _f(p[4])
        if pc <= 0:
            continue
        bids = [(_f(p[i]), int(_f(p[i + 1])) * 100) for i in (9, 11, 13, 15, 17) if _f(p[i]) > 0 and _f(p[i + 1]) > 0]
        asks = [(_f(p[i]), int(_f(p[i + 1])) * 100) for i in (19, 21, 23, 25, 27) if _f(p[i]) > 0 and _f(p[i + 1]) > 0]
        up = _f(p[47]) if len(p) > 47 else 0.0
        dn = _f(p[48]) if len(p) > 48 else 0.0
        out[sym] = {"symbol": sym, "name": p[1].strip(), "code": p[2], "last": last or pc, "prev_close": pc,
                    "open": _f(p[5]), "high": _f(p[33]), "low": _f(p[34]), "time": p[30],
                    "bids": bids, "asks": asks, "up": up, "dn": dn,
                    "pct": _f(p[32]), "amount": _f(p[37]) * 1e4 if len(p) > 37 else 0.0}
    return out


class LiveDesk:
    def __init__(self, eng: "SimEngine", cash: float = 1_000_000.0) -> None:
        self.eng = eng
        self.enabled = False
        self.account = Account("L", "U", cash)
        self.initial = cash
        self.fees = Fees()
        self.quotes: dict[str, dict[str, Any]] = {}
        self._fetched: dict[str, float] = {}
        self.consumed: dict[tuple[str, str, int, float], int] = {}
        self.orders: dict[int, dict[str, Any]] = {}
        self.fills: list[dict[str, Any]] = []
        self.trade_date: Optional[str] = None
        self._oid = 0
        self.watch: list[str] = []

    # -- quotes ---------------------------------------------------------------------------
    def fetch(self, syms: list[str]) -> None:
        from . import browser
        need = [s for s in syms if time.time() - self._fetched.get(s, 0.0) >= FRESH_SEC]
        if not need or browser.in_browser():
            return                    # the page loads quotes itself and calls ingest()
        try:
            req = urllib.request.Request(QT_URL + ",".join(need), headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=3.0) as r:
                text = r.read().decode("gbk", "replace")
        except Exception:
            return
        self.ingest(text)

    def ingest(self, text: str) -> list[str]:
        got = parse_qt(text)
        now = time.time()
        for sym, q in got.items():
            prev = self.quotes.get(sym)
            if prev is None or prev["time"] != q["time"]:
                self.consumed = {k: v for k, v in self.consumed.items() if k[0] != sym}
            self.quotes[sym] = q
            self._fetched[sym] = now
            self._roll(q["time"][:8])
        for sym in got:
            self._match_resting(sym)
        return list(got)

    def _roll(self, ymd: str) -> None:
        if len(ymd) != 8:
            return
        d = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}"
        if self.trade_date is None:
            self.trade_date = d
        elif d > self.trade_date:
            self.trade_date = d
            for o in self.orders.values():
                if o["status"] in ("已报", "部成"):    # 当日有效：收盘未成交部分自动撤销，解冻资金/股份
                    self._release(o)
                    o["status"] = "已撤(收盘)" if o["filled"] == 0 else "部撤(收盘)"
            self.account.roll_day()           # T+1：新的真实交易日，昨日买入变为可卖

    @staticmethod
    def _in_session(q: dict[str, Any]) -> bool:
        hms = q["time"][8:14]
        return any(a <= hms <= b for a, b in SESSIONS)

    # -- trading ----------------------------------------------------------------------------
    def place(self, symbol: str, side: str, price: float, qty: int) -> dict[str, Any]:
        sym = R.normalize_symbol(symbol)
        if R.is_us_symbol(sym):
            return {"ok": False, "err": "实盘模式目前只支持 A 股"}
        self.fetch([sym])
        q = self.quotes.get(sym)
        if q is None:
            return {"ok": False, "err": "取不到该股票的实时行情"}
        sd = BUY if side.upper() in ("BUY", "B", "买入") else SELL
        if not price or price <= 0:
            return {"ok": False, "err": "请输入委托价格"}
        if abs(price * 100 - round(price * 100)) > 1e-6:
            return {"ok": False, "err": "委托价格须为 0.01 元的整数倍"}
        price = round(price, 2)
        ex, board = R.classify(sym, q["name"])
        h = self.account.h(sym)
        err = R.validate_qty(board, ex, sd, int(qty), h.sellable, False)
        if err:
            return {"ok": False, "err": err}
        if q["up"] and q["dn"] and not (q["dn"] - 1e-6 <= price <= q["up"] + 1e-6):
            return {"ok": False, "err": f"委托价格超出涨跌停限制 [{q['dn']:.2f}, {q['up']:.2f}]"}
        if sd == BUY:
            need = price * qty * 1.0005 + self.fees.commission_min
            if not self.account.reserve_buy(need):
                return {"ok": False, "err": "可用资金不足"}
        else:
            if not self.account.reserve_sell(sym, qty):
                return {"ok": False, "err": "可卖数量不足（T+1：今日买入的股票下一交易日才能卖出）"}
            need = 0.0
        self._oid += 1
        rec = {"oid": self._oid, "symbol": sym, "name": q["name"], "side": "买入" if sd == BUY else "卖出",
               "price": round(price, 2), "qty": int(qty), "filled": 0, "amount": 0.0, "avg_price": 0.0,
               "status": "已报", "time": time.strftime("%H:%M:%S", time.gmtime(time.time() + 8 * 3600)), "date": self.trade_date or "",
               "reserved": need, "_side": sd}
        self.orders[rec["oid"]] = rec
        self._match(rec, q)
        return {"ok": True, "order": self._pub(rec)}

    def cancel(self, oid: int) -> dict[str, Any]:
        rec = self.orders.get(int(oid))
        if rec is None or rec["status"] not in ("已报", "部成"):
            return {"ok": False, "err": "该委托当前不可撤"}
        self._release(rec)
        rec["status"] = "已撤" if rec["filled"] == 0 else "部撤"
        return {"ok": True, "order": self._pub(rec)}

    def _release(self, rec: dict[str, Any]) -> None:
        left = rec["qty"] - rec["filled"]
        if rec["_side"] == BUY:
            self.account.release_buy(rec["reserved"])
            rec["reserved"] = 0.0
        else:
            self.account.release_sell(rec["symbol"], left)

    def _match_resting(self, sym: str) -> None:
        q = self.quotes.get(sym)
        if q is None:
            return
        for rec in list(self.orders.values()):
            if rec["symbol"] == sym and rec["status"] in ("已报", "部成"):
                self._match(rec, q)

    def _match(self, rec: dict[str, Any], q: dict[str, Any]) -> None:
        if not self._in_session(q):
            return
        sd = rec["_side"]
        levels = q["asks"] if sd == BUY else q["bids"]
        snap = q["time"]
        for px, vol in levels:
            left = rec["qty"] - rec["filled"]
            if left <= 0:
                break
            if (sd == BUY and px > rec["price"] + 1e-9) or (sd == SELL and px < rec["price"] - 1e-9):
                break
            key = (rec["symbol"], "ask" if sd == BUY else "bid", int(round(px * 100)), float(snap or 0))
            avail = vol - self.consumed.get(key, 0)
            n = min(left, avail)
            if n <= 0:
                continue
            self.consumed[key] = self.consumed.get(key, 0) + n
            self._fill(rec, px, n)
        if rec["filled"] >= rec["qty"]:
            rec["status"] = "已成"
            if sd == BUY and rec["reserved"] > 0:
                self.account.release_buy(rec["reserved"])
                rec["reserved"] = 0.0
        elif rec["filled"] > 0:
            rec["status"] = "部成"

    def _fill(self, rec: dict[str, Any], px: float, n: int) -> None:
        amt = px * n
        bf, sf, tf = self.fees.calc(rec["_side"], amt)
        fee = bf + sf + tf
        sym = rec["symbol"]
        if rec["_side"] == BUY:
            use = min(rec["reserved"], amt + fee)
            self.account.settle_buy(sym, n, px, fee, use)
            rec["reserved"] -= use
        else:
            self.account.settle_sell(sym, n, px, fee)
        rec["filled"] += n
        rec["amount"] += amt
        rec["avg_price"] = round(rec["amount"] / rec["filled"], 3)
        self.fills.append({"time": time.strftime("%H:%M:%S", time.gmtime(time.time() + 8 * 3600)), "date": self.trade_date, "oid": rec["oid"],
                           "symbol": sym, "name": rec["name"], "side": rec["side"], "price": px, "qty": n,
                           "amount": round(amt, 2), "fee": round(fee, 2)})
        if len(self.fills) > 1000:
            del self.fills[:200]

    @staticmethod
    def _pub(rec: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in rec.items() if not k.startswith("_") and k != "reserved"}

    # -- views --------------------------------------------------------------------------------
    def account_view(self) -> dict[str, Any]:
        u = self.account
        pos, mv = [], 0.0
        for s, h in u.holdings.items():
            if h.total <= 0:
                continue
            q = self.quotes.get(s)
            px = q["last"] if q else h.avg_cost()
            v = h.total * px
            mv += v
            pos.append({"symbol": s, "name": q["name"] if q else s, "qty": h.total, "sellable": h.sellable,
                        "today_bought": h.new, "cost": round(h.avg_cost(), 3), "price": px,
                        "market_value": round(v, 2), "pnl": round(v - h.cost, 2)})
        eq = u.cash + mv
        return {"cash": round(u.cash, 2), "free_cash": round(u.free_cash, 2), "market_value": round(mv, 2),
                "equity": round(eq, 2), "initial": self.initial, "total_pnl": round(eq - self.initial, 2),
                "fees": round(u.fees_paid, 2), "positions": pos, "trade_date": self.trade_date}

    def quote_view(self, sym: str) -> Optional[dict[str, Any]]:
        q = self.quotes.get(sym)
        if q is None:
            return None
        out = dict(q)
        out["bids"] = [{"price": p, "vol": v // 100} for p, v in q["bids"]]
        out["asks"] = [{"price": p, "vol": v // 100} for p, v in q["asks"]]
        out["in_session"] = self._in_session(q)
        out["age_sec"] = round(time.time() - self._fetched.get(sym, 0.0), 1)
        return out

    def call(self, a: dict[str, Any]) -> Any:
        act = str(a.get("action", "status"))
        if act == "enable":
            self.enabled = True
        elif act == "disable":
            self.enabled = False
        elif act == "ingest":
            return {"symbols": self.ingest(str(a.get("raw", "")))}
        elif act == "quote":
            sym = R.normalize_symbol(str(a.get("symbol", "")))
            self.fetch([sym] + [s for s in self.account.holdings if s != sym][:20])
            for s in list(self.quotes):
                self._match_resting(s)
            return self.quote_view(sym)
        elif act == "order":
            return self.place(str(a.get("symbol", "")), str(a.get("side", "BUY")), float(a.get("price") or 0),
                              int(a.get("qty") or 0))
        elif act == "cancel":
            return self.cancel(int(a.get("oid") or 0))
        elif act == "reset":
            self.__init__(self.eng, float(a.get("cash") or 1_000_000.0))
        return {"enabled": self.enabled, "account": self.account_view(),
                "orders": [self._pub(o) for o in sorted(self.orders.values(), key=lambda o: -o["oid"])][:100],
                "fills": list(reversed(self.fills[-100:])),
                "note": "实盘模式：真实五档行情 + 本地扣减可用量撮合（纸面交易，不影响真实市场）"}

    # -- persistence ---------------------------------------------------------------------
    def state(self) -> dict[str, Any]:
        u = self.account
        return {"cash": u.cash, "initial": self.initial, "fees": u.fees_paid, "realized": u.realized_pnl,
                "trade_date": self.trade_date, "enabled": self.enabled,
                "holdings": {s: {"old": h.old, "new": h.new, "cost": h.cost} for s, h in u.holdings.items() if h.total > 0},
                "fills": self.fills[-300:]}

    def load_state(self, d: dict[str, Any]) -> None:
        if not d:
            return
        u = self.account
        u.cash = float(d.get("cash", u.cash))
        self.initial = float(d.get("initial", self.initial))
        u.fees_paid = float(d.get("fees", 0.0))
        u.realized_pnl = float(d.get("realized", 0.0))
        self.trade_date = d.get("trade_date")
        self.enabled = bool(d.get("enabled", False))
        for s, h in (d.get("holdings") or {}).items():
            x = u.h(s)
            x.old, x.new, x.cost = int(h.get("old", 0)), int(h.get("new", 0)), float(h.get("cost", 0.0))
        today = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 8 * 3600))     # 北京时间
        if self.trade_date and self.trade_date < today:
            u.roll_day()
        self.fills = list(d.get("fills") or [])
