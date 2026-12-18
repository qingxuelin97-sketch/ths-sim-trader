"""盘口雷达与主力跟庄猎手：只用公开信息推断主力动向（旧版 tactical-orderflow / 主力跟庄猎手接回）。

公开信息的口径
  * 十档盘口与逐笔委托（Level-2 行情可见）：每档挂单量、单笔委托大小与挂出时间；
  * 逐笔成交：价格、数量、主动买卖方向；
  * 日 K、龙虎榜席位、F10 股东户数。
  不读取任何账户身份、持仓或成本——判断全部是“疑似”，可能看错，和真实看盘一样。

阈值都是看盘软件常见的经验参数（ASSUMPTION），不是交易所规则。
"""
from __future__ import annotations

import statistics
from typing import TYPE_CHECKING, Any, Optional

from . import rules as R
from .book import BUY, SELL

if TYPE_CHECKING:
    from .engine import SimEngine
    from .market import StockMarket

WALL_MULT = 4.0            # 某档挂单 ≥ 十档中位数的 4 倍
WALL_MULT5 = 3.0           # 且 ≥ 前五档中位数的 3 倍（排除盘口本来就厚、深处稀薄的情况）→ 大单墙
WALL_MIN_AMT = 300_000.0   # 且金额 ≥ 30 万元
ABSORB_MULT = 3.0          # 5 分钟内在同一价位成交量 ≥ 当前显示量 3 倍 → 持续承接/持续出货（疑似冰山）
CVD_WINDOW = 1800.0        # 主动买卖差（CVD）观察窗口 30 分钟
CVD_RATIO = 0.10           # |CVD| / 成交量 ≥ 10% 视为方向明显
MIN_CVD_MIN = 10           # 连续竞价开始 10 分钟后才判断量价背离（开盘头几分钟数据太少）
PRICE_MOVE = 0.003         # 同期价格变动 ≥ 0.3% 才谈背离
BIG_TRADE_AMT = 1_000_000  # 超大单：单笔主动成交 ≥ 100 万元
PULL_SEC = 60.0            # 大单墙出现后 60 秒内消失且成交不足 30% → 闪撤


def _amt(m: "StockMarket", price_c: int, qty: int) -> float:
    return price_c / 100.0 * qty * m.fx_rate


class _Memory:
    """Per-stock memory of walls seen on earlier polls (to spot walls pulled without trading)."""

    def __init__(self) -> None:
        self.walls: dict[tuple[int, int], dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []


def _mem(eng: "SimEngine", sym: str) -> _Memory:
    store = eng.__dict__.setdefault("_radar_mem", {})
    x = store.get(sym)
    if x is None or getattr(x, "date", None) != eng.date:
        x = _Memory()
        x.date = eng.date                      # type: ignore[attr-defined]
        store[sym] = x
    return x


def _walls(m: "StockMarket") -> list[dict[str, Any]]:
    out = []
    for side in (BUY, SELL):
        lv = m.book.depth(side, 10)
        if len(lv) < 3:
            continue
        med = statistics.median(q for _, q, _ in lv) or 1
        med5 = statistics.median(q for _, q, _ in lv[:5]) or 1
        for k, (p, q, n) in enumerate(lv):
            amt = _amt(m, p, q)
            if q >= WALL_MULT * med and q >= WALL_MULT5 * med5 and amt >= WALL_MIN_AMT:
                orders = m.book.levels[side].get(p) or ()
                big = max((o.rem for o in orders), default=0)          # 逐笔委托里最大的一笔
                oldest = min((o.ts for o in orders), default=m.t)
                out.append({"side": "买" if side == BUY else "卖", "level": k + 1, "price": round(p / 100.0, 2),
                            "qty": q, "amount": round(amt, 0), "x_median": round(q / med, 1),
                            "largest_order": big, "age_sec": round(max(0.0, m.t - oldest), 0),
                            "_key": (side, p)})
    return out


def _tape(m: "StockMarket", seconds: float) -> list[tuple[float, int, int, int]]:
    t0 = m.t - seconds
    out = []
    for rec in reversed(m.tape):
        if rec[0] < t0:
            break
        out.append((rec[0], rec[1], rec[2], rec[3]))         # (t, price, qty, aggressor side) — no identities
    out.reverse()
    return out


def orderflow(eng: "SimEngine", sym: str) -> dict[str, Any]:
    """盘口雷达（单只股票）：大单墙、持续承接/出货、CVD 背离、闪撤、超大单。"""
    m = eng.markets[sym]
    mem = _mem(eng, sym)
    walls = _walls(m)
    # walls that vanished since the last poll without trading → 闪撤
    now_keys = {w["_key"] for w in walls}
    tape5 = _tape(m, 300.0)
    for key, w in list(mem.walls.items()):
        if key in now_keys:
            continue
        side, p = key
        traded = sum(q for tt, px, q, _s in tape5 if px == p and tt >= w["seen"])
        lived = m.t - w["seen"]                      # upper bound: it vanished between two polls
        if traded < 0.3 * w["qty"] and lived <= 2 * PULL_SEC:
            mem.events.append({"time": R.clock_str(m.t),
                               "t": m.t, "kind": "闪撤", "text": f"{'买' if side == BUY else '卖'}方 {p / 100:.2f} 的大单墙"
                               f"（{w['qty'] // 100:,} 手）挂出不到 {max(1.0, lived):.0f} 秒就撤掉，几乎没有成交"})
        mem.walls.pop(key, None)
    for w in walls:
        prev = mem.walls.get(w["_key"])
        mem.walls[w["_key"]] = {"qty": w["qty"], "seen": prev["seen"] if prev else m.t, "last": m.t}
    mem.events = mem.events[-20:]

    # absorption at the touch (iceberg-like): traded at bid1/ask1 ≫ what is displayed there
    absorb = []
    bid, ask = m.book.best_bid(), m.book.best_ask()
    for side, px in ((BUY, bid), (SELL, ask)):
        if px is None:
            continue
        hit = sum(q for _, p, q, s in tape5 if p == px and s == -side)       # sellers hitting the bid / buyers lifting the ask
        shown = m.book.qty_at(side, px)
        if shown > 0 and hit >= ABSORB_MULT * shown and _amt(m, px, hit) >= WALL_MIN_AMT:
            absorb.append({"side": "买一持续承接" if side == BUY else "卖一持续出货", "price": round(px / 100.0, 2),
                           "traded": hit, "shown": shown, "x_shown": round(hit / shown, 1)})

    # CVD over 30 minutes vs price
    tw = _tape(m, CVD_WINDOW)
    buy = sum(q for _, _, q, s in tw if s == BUY)
    sell = sum(q for _, _, q, s in tw if s == SELL)
    tot = max(1, buy + sell)
    cvd_ratio = (buy - sell) / tot
    p_first = tw[0][1] if tw else m.last_or_prev()
    p_now = m.last_or_prev()
    move = p_now / p_first - 1.0 if p_first else 0.0
    traded_min = max(0.0, (min(m.t, R.T_1500) - R.T_0930) / 60.0)     # continuous trading so far
    if traded_min < MIN_CVD_MIN:
        div, div_cn = "INSUFFICIENT", f"连续竞价不足 {MIN_CVD_MIN} 分钟，暂不判断量价背离"
        cvd_ratio_for_guess = 0.0
    elif move <= -PRICE_MOVE and cvd_ratio >= CVD_RATIO:
        div, div_cn = "BULLISH_ABSORPTION", "底背离：价格下跌但主动买入占优（疑似有资金在低位承接）"
    elif move >= PRICE_MOVE and cvd_ratio <= -CVD_RATIO:
        div, div_cn = "BEARISH_DISTRIBUTION", "顶背离：价格上涨但主动卖出占优（疑似边拉边出）"
    elif cvd_ratio >= CVD_RATIO:
        div, div_cn = "ALIGNED_BULL", "量价同向：主动买入推动上涨"
    elif cvd_ratio <= -CVD_RATIO:
        div, div_cn = "ALIGNED_BEAR", "量价同向：主动卖出压低价格"
    else:
        div, div_cn = "NEUTRAL", "多空均衡"
    if traded_min >= MIN_CVD_MIN:
        cvd_ratio_for_guess = cvd_ratio

    big = [(t, p, q, s) for t, p, q, s in _tape(m, 600.0) if _amt(m, p, q) >= BIG_TRADE_AMT]
    big_net = sum(_amt(m, p, q) * s for _, p, q, s in big)

    # tactical inference (疑似)
    ask_wall = any(w["side"] == "卖" and w["level"] <= 5 for w in walls)
    bid_wall = any(w["side"] == "买" and w["level"] <= 5 for w in walls)
    bid_abs = any(a["side"] == "买一持续承接" for a in absorb)
    ask_abs = any(a["side"] == "卖一持续出货" for a in absorb)
    pulls = [e for e in mem.events if m.t - e["t"] <= 600]
    r5 = (p_now / _price_ago(m, 300.0) - 1.0) if _price_ago(m, 300.0) else 0.0
    cands: list[tuple[int, str, str]] = []
    sp = 1 + int(bid_abs) + int(cvd_ratio_for_guess >= CVD_RATIO) if ask_wall else 0
    sd = 1 + int(ask_abs) + int(cvd_ratio_for_guess <= -CVD_RATIO) if bid_wall else 0
    if sp >= 2 and sp >= sd:
        cands.append((sp, "疑似压单吸筹", "上方大卖单压着价格，下方却一直有人接（卖墙不动、主动买入或买一持续成交）"))
    if sd >= 2 and sd > sp:
        cands.append((sd, "疑似托单派发", "下方大买单托着让人放心，上方却一直有人卖（买墙不动、主动卖出或卖一持续成交）"))
    if r5 <= -0.015 and bid_abs:
        cands.append((3, "疑似洗盘挖坑", "5 分钟急跌后低位有持续承接"))
    if r5 >= 0.012 and (pulls or div == "BEARISH_DISTRIBUTION"):
        cands.append((3, "疑似诱多", "快速拉升伴随大单闪撤或主动卖出占优"))
    cands.sort(key=lambda x: -x[0])
    guesses = [(a, b) for _, a, b in cands[:2]]
    if not guesses:
        guesses.append(("未见明显主力手法", "盘口没有可识别的大单墙、持续承接或背离"))

    hc = {}
    try:
        from .universe import load_f10
        f10 = load_f10(sym) if not R.is_us_symbol(sym) else {}
        if f10.get("holders_count"):
            hc = {"holders_count": f10["holders_count"], "date": f10.get("holders_count_date", ""),
                  "change_pct": f10.get("holders_count_change_pct")}
    except Exception:
        hc = {}
    return {
        "symbol": sym, "name": m.spec.name, "time": R.clock_str(m.t),
        "walls": [{k: v for k, v in w.items() if k != "_key"} for w in walls],
        "absorption": absorb,
        "cvd": {"window_min": int(min(CVD_WINDOW / 60, traded_min)), "buy": buy, "sell": sell, "ratio": round(cvd_ratio, 3),
                "price_move_pct": round(move * 100, 2), "divergence": div, "divergence_cn": div_cn},
        "big_trades": {"count": len(big), "net_amount": round(big_net, 0), "threshold": BIG_TRADE_AMT},
        "events": list(reversed(mem.events[-10:])),
        "guess": [{"label": a, "why": b} for a, b in guesses],
        "holders": hc,
        "note": "只用公开盘口、逐笔成交、F10 推断，可能误判；本模拟里的 AI 主力是否在场只有打开沙盒才能看到",
    }


def _price_ago(m: "StockMarket", seconds: float) -> Optional[int]:
    t0 = m.t - seconds
    p = None
    for rec in reversed(m.tape):
        p = rec[1]
        if rec[0] < t0:
            break
    return p


# ---------------------------------------------------------------------------------- 跟庄猎手
def _daily_signals(bars: list[dict[str, Any]], today: Optional[dict[str, Any]], vol_ratio: float) -> list[tuple[str, float]]:
    out: list[tuple[str, float]] = []
    past = [b for b in bars if b.get("close")][-20:]
    if len(past) < 12:
        return out
    closes = [b["close"] for b in past]
    vols = [max(0.0, float(b.get("volume") or b.get("volume_lots", 0) * 100)) for b in past]
    hi20 = max(b["high"] for b in past)
    lo20 = min(b["low"] for b in past)
    c10 = closes[-10:]
    box = (max(c10) - min(c10)) / max(0.01, min(c10))
    v5 = sum(vols[-5:]) / 5.0
    v20 = sum(vols) / len(vols)
    if box <= 0.12 and v20 > 0 and v5 >= 1.15 * v20 and abs(c10[-1] / c10[0] - 1.0) <= 0.05:
        out.append(("箱体横盘、近 5 日温和放量（疑似吸筹）", 2.0))
    prior = past[:-5]
    if prior:
        floor = min(b["low"] for b in prior)
        for b in past[-5:]:
            if b["low"] < floor * 0.99 and b["close"] > floor:
                out.append(("近 5 日跌破前低后收回（疑似挖坑洗盘）", 1.5))
                break
    if today is not None:
        c = today["close"]
        if c >= hi20 * 0.998 and vol_ratio >= 1.5:
            out.append((f"放量突破 20 日高点（量比 {vol_ratio:.1f}）", 3.0))
        body = abs(today["close"] - today["open"])
        upper = today["high"] - max(today["close"], today["open"])
        if c >= hi20 * 0.95 and upper >= 2 * max(body, 0.01) and vol_ratio >= 2.0:
            out.append(("高位放量长上影（疑似派发）", -3.0))
        if c > 0 and closes[-1] > 0 and closes[-1] / lo20 - 1.0 >= 0.5 and vol_ratio >= 2.0:
            out.append(("20 日内涨幅已超 50% 且放巨量（高位风险）", -2.0))
    return out


def _lhb_signal(eng: "SimEngine", sym: str, days: int = 3) -> list[tuple[str, float]]:
    out: list[tuple[str, float]] = []
    net_hot, net_inst = 0.0, 0.0
    for d in eng.regulator.lhb_hist[-days:]:
        for e in d["entries"]:
            if e["symbol"] != sym:
                continue
            seen = set()
            for s in e.get("buy_seats", []) + e.get("sell_seats", []):
                key = (s["seat"], s["buy"], s["sell"])            # a seat on both lists is the same seat
                if key in seen or s["seat"].startswith("本人"):
                    continue
                seen.add(key)
                if s["seat"].startswith("游资"):
                    net_hot += s.get("net", s["buy"] - s["sell"])
                elif s["seat"].startswith("机构专用"):
                    net_inst += s.get("net", s["buy"] - s["sell"])
    if net_hot > 0:
        out.append((f"龙虎榜游资席位净买 {net_hot / 1e4:,.0f} 万", 2.0))
    elif net_hot < 0:
        out.append((f"龙虎榜游资席位净卖 {-net_hot / 1e4:,.0f} 万", -1.5))
    if net_inst > 0:
        out.append((f"龙虎榜机构专用净买 {net_inst / 1e4:,.0f} 万", 1.5))
    elif net_inst < 0:
        out.append((f"龙虎榜机构专用净卖 {-net_inst / 1e4:,.0f} 万", -2.0))
    return out


_REAL: dict[str, list[dict[str, Any]]] = {}


def _real_bars(sym: str, n: int = 25) -> list[dict[str, Any]]:
    """Last real daily bars of a whole-market stock, only where they are cheap to read: the local
    cache (data/universe/klines) or, in the browser, a shard that is already loaded."""
    hit = _REAL.get(sym)
    if hit is not None:
        return hit
    from . import browser
    from . import universe as U
    rows: list[dict[str, Any]] = []
    if browser.in_browser():
        sh = browser._shards.get(browser.shard_of(sym))
        if sh is None:
            return []                       # not loaded yet: do not fetch a 600 KB shard for a scan
        rows = [{"time": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4], "volume_lots": r[5]}
                for r in sh.get(sym, [])[-n:]]
    else:
        rows = U._read_rows(U.DATA_DIR / "universe" / "klines" / f"{sym}.json")[-n:]
    bars = [{"date": r.get("time", ""), "open": float(r["open"]), "high": float(r["high"]), "low": float(r["low"]),
             "close": float(r["close"]), "volume": float(r.get("volume_lots", 0)) * 100} for r in rows]
    try:
        from .chips import forward_adjust
        bars = forward_adjust(bars, U.classify(sym)[1])     # remove ex-rights gaps
    except Exception:
        pass
    _REAL[sym] = bars
    return bars


def hunter(eng: "SimEngine", limit: int = 50) -> dict[str, Any]:
    """主力跟庄猎手：全市场按公开信息打分（日 K 形态 + 量比 + 龙虎榜；完整模拟的股票再加盘口雷达）。"""
    rows: list[dict[str, Any]] = []
    t = eng.t
    elapsed = max(0.0, (min(t, R.T_1500) - R.T_0930) / 60.0)
    wm = eng.l0
    lhb_syms = {e["symbol"] for d in eng.regulator.lhb_hist[-3:] for e in d["entries"]}
    # 1) fully simulated stocks: daily structure + order flow
    for sym, m in eng.markets.items():
        if m.spec.board == "US":
            continue
        vr = (m.volume / max(1.0, elapsed)) / max(1.0, m.spec.adv_shares / 240.0) if elapsed > 0.5 else 0.0
        today = None
        if m.open is not None:
            c = m.last_or_prev() / 100.0
            today = {"open": m.open / 100.0, "high": (m.high or m.open) / 100.0, "low": (m.low or m.open) / 100.0,
                     "close": c}
        sig = _daily_signals(m.history, today, vr if elapsed >= 30 else 0.0) + _lhb_signal(eng, sym)
        if elapsed >= 30:                         # 盘口与 CVD 信号同样在开盘半小时后才计入
            of = orderflow(eng, sym)
            g = of["guess"][0]["label"]
            if g != "未见明显主力手法":
                sig.append((f"盘口：{g}", 1.5 if g in ("疑似压单吸筹", "疑似洗盘挖坑") else -1.5))
            if of["cvd"]["divergence"] == "BULLISH_ABSORPTION":
                sig.append(("30 分钟 CVD 底背离", 1.0))
            elif of["cvd"]["divergence"] == "BEARISH_DISTRIBUTION":
                sig.append(("30 分钟 CVD 顶背离", -1.0))
        pct = (m.last_or_prev() / m.prev_close - 1.0) * 100 if m.prev_close else 0.0
        rows.append(_row(sym, m.spec.name, m.spec.board, m.last_or_prev() / 100.0, pct, vr, sig, True))
    # 2) the rest of the market (whole-market layer): today's 量比/涨幅 + simulated daily bars + 龙虎榜
    if wm is not None:
        import numpy as np
        cols = wm.columns(R.minute_index(t) if t >= R.T_0930 else 0, elapsed)
        vr_all = cols["vol_ratio"]
        cand = set(int(i) for i in np.argsort(-np.nan_to_num(vr_all))[:300]) if elapsed >= 30 else set()
        cand |= {wm.index[s] for s in lhb_syms if s in wm.index}
        for i in cand:
            sym = wm.syms[i]
            if sym in eng.markets:
                continue
            real = _real_bars(sym)
            last_real = real[-1]["date"] if real else ""
            bars = real + [b for b in wm.bar_history(sym) if b["date"] > last_real]
            today = None
            if not np.isnan(wm.open[i]):
                today = {"open": float(wm.open[i]), "high": float(wm.high[i]), "low": float(wm.low[i]),
                         "close": float(wm.last[i])}
            vr = float(vr_all[i])
            sig = _daily_signals(bars, today, vr if elapsed >= 30 else 0.0) + _lhb_signal(eng, sym)
            if vr >= 3.0 and elapsed >= 30:           # 开盘半小时内量比普遍偏高，不计
                sig.append((f"量比 {vr:.1f}（成交异常放大）", 1.0))
            rows.append(_row(sym, wm.names[i], wm.board[i], float(wm.last[i]), float(cols["pct"][i]), vr, sig, False))
    rows = [r for r in rows if r["signals"]]
    rows.sort(key=lambda r: -r["score"])
    return {"rows": rows[:max(1, min(200, int(limit)))], "time": R.clock_str(t),
            "note": "按公开信息（日 K 形态、量比、龙虎榜席位、盘口）打分，分数高只代表“像有主力在吸筹/拉升”，"
                    "负分代表“像在派发”；可能误判。本模拟里的 AI 主力只有打开沙盒才能看到"}


def _row(sym: str, name: str, board: str, price: float, pct: float, vr: float, sig: list[tuple[str, float]],
         full: bool) -> dict[str, Any]:
    score = round(sum(w for _, w in sig), 1)
    stage = "疑似派发" if score <= -2 else ("疑似拉升" if any("突破" in s for s, _ in sig) and score > 0
                                            else ("疑似吸筹" if score >= 2 else "观察"))
    return {"symbol": sym, "code": sym[2:], "name": name, "board": board, "price": round(price, 2),
            "pct": round(pct, 2), "vol_ratio": round(vr, 2), "score": score, "stage": stage,
            "signals": [s for s, _ in sig], "full_sim": full}
