"""Build the whole-market universe: every A-share on SSE / SZSE / BSE (incl. ST, *ST), no NEQ.

Outputs
  data/universe/universe.json   compact per-stock table (committed; ~1 MB):
                                 code, name, board, industry, prev close, shares, and
                                 parameters estimated from each stock's own real daily K:
                                 σ, market β, industry β, idiosyncratic σ, ADV, gap size,
                                 mean range, turnover, limit-hit frequency, pinyin initials.
  data/universe/klines/<sym>.json  recent real daily bars per stock (cache, not committed;
                                 the Pages build publishes them as static files).

Sources (tested 2026-12-17):
  list      新浪 Market_Center.getHQNodeData node=hs_a (沪深京 A 股，含北交所) — fallback 东方财富 push2delay
  industry  新浪「申万行业」一级节点 (sw_*)
  daily K   新浪 CN_MarketDataService.getKLineData (不复权；送转除权用跳空检测还原) — fallback 腾讯 fqkline

Usage:  python tools/fetch_universe.py [--days 250] [--workers 8] [--limit N] [--no-klines]
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "universe"
KL_DIR = OUT_DIR / "klines"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
SINA_REF = {"Referer": "https://finance.sina.com.cn", "User-Agent": UA}
SINA_LIST = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
SINA_COUNT = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeStockCount"
SINA_NODES = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodes"
SINA_KLINE = "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
TX_KLINE = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
EM_LIST = "https://push2delay.eastmoney.com/api/qt/clist/get"


def http_get(url: str, headers: dict | None = None, retries: int = 4, timeout: float = 15.0) -> str:
    last = None
    for k in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
            for enc in ("utf-8", "gbk"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", "replace")
        except Exception as e:          # network hiccup / rate limit: back off and retry
            last = e
            time.sleep(0.6 * (2 ** k) + random.random() * 0.3)
    raise RuntimeError(f"GET failed: {url[:120]} ({last})")


# --------------------------------------------------------------------------- classification

def board_of(sym: str, name: str) -> tuple[str, str] | None:
    """(exchange, board) or None for anything that is not an A share (B shares etc.)."""
    ex, code = sym[:2].upper(), sym[2:]
    if ex == "BJ" or code.startswith(("43", "83", "87", "88", "92")):
        return "BJ", "BSE"
    if ex == "SH":
        if code.startswith(("688", "689")):
            return "SH", "STAR"
        if not code.startswith("6"):
            return None                                  # 900xxx B 股
    elif ex == "SZ":
        if code.startswith(("300", "301")):
            return "SZ", "CHINEXT"
        if not code.startswith(("000", "001", "002", "003", "004")):
            return None                                  # 200xxx B 股
    else:
        return None
    if "ST" in name.upper():
        return ex, "ST"
    return ex, "MAIN"


def initials(name: str) -> str:
    try:
        from pypinyin import Style, lazy_pinyin
        parts = lazy_pinyin(name, style=Style.FIRST_LETTER, errors="default")
        s = "".join(parts)
    except Exception:
        s = name
    return "".join(ch for ch in s.upper() if ch.isalnum())


# --------------------------------------------------------------------------- list

def fetch_list_sina() -> list[dict]:
    n = int(json.loads(http_get(f"{SINA_COUNT}?node=hs_a", SINA_REF)))
    pages = math.ceil(n / 100)
    rows: list[dict] = []

    def page(p: int) -> list[dict]:
        url = f"{SINA_LIST}?page={p}&num=100&sort=symbol&asc=1&node=hs_a&symbol=&_s_r_a=page"
        return json.loads(http_get(url, SINA_REF))

    with ThreadPoolExecutor(4) as pool:
        for part in pool.map(page, range(1, pages + 1)):
            rows.extend(part or [])
    out = []
    for r in rows:
        try:
            price = float(r.get("trade") or 0) or float(r.get("settlement") or 0)
            pc = float(r.get("settlement") or 0) or price
            out.append({
                "symbol": r["symbol"], "code": r["code"], "name": r["name"].replace(" ", ""),
                "price": price, "prev_close": pc,
                "total_shares": float(r.get("mktcap") or 0) * 1e4 / price if price > 0 else 0.0,
                "float_shares": float(r.get("nmc") or 0) * 1e4 / price if price > 0 else 0.0,
                "turnover_pct": float(r.get("turnoverratio") or 0),
                "volume": float(r.get("volume") or 0), "amount": float(r.get("amount") or 0),
                "pe": float(r.get("per") or 0), "pb": float(r.get("pb") or 0),
            })
        except (KeyError, TypeError, ValueError):
            continue
    print(f"list: sina hs_a {len(out)} rows (reported {n})")
    return out


def fetch_list_em() -> list[dict]:
    fs = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048"
    out: list[dict] = []
    for p in range(1, 80):
        url = (f"{EM_LIST}?pn={p}&pz=100&po=1&np=1&fltt=2&invt=2&fid=f12&fs={fs}"
               "&fields=f2,f12,f13,f14,f18,f20,f21,f8,f5,f6")
        d = json.loads(http_get(url)).get("data") or {}
        diff = d.get("diff") or []
        if not diff:
            break
        for r in diff:
            mk = {0: "sz", 1: "sh"}.get(r.get("f13"), "sz")
            code = str(r["f12"])
            if code.startswith(("43", "83", "87", "88", "92")):
                mk = "bj"
            price = float(r.get("f2") or 0) if r.get("f2") not in ("-", None) else 0.0
            pc = float(r.get("f18") or 0) if r.get("f18") not in ("-", None) else price
            price = price or pc
            cap = float(r.get("f20") or 0) if r.get("f20") not in ("-", None) else 0.0
            fcap = float(r.get("f21") or 0) if r.get("f21") not in ("-", None) else 0.0
            out.append({"symbol": mk + code, "code": code, "name": str(r["f14"]).replace(" ", ""),
                        "price": price, "prev_close": pc,
                        "total_shares": cap / price if price > 0 else 0.0,
                        "float_shares": fcap / price if price > 0 else 0.0,
                        "turnover_pct": float(r.get("f8") or 0) if r.get("f8") not in ("-", None) else 0.0,
                        "volume": 0.0, "amount": 0.0, "pe": 0.0, "pb": 0.0})
    print(f"list: eastmoney {len(out)} rows")
    return out


def fetch_sw_industries() -> dict[str, str]:
    """symbol -> 申万一级行业 (新浪节点 sw_*)."""
    tree = json.loads(http_get(SINA_NODES, SINA_REF))
    nodes: list[tuple[str, str]] = []

    def walk(n):
        if isinstance(n, list):
            if len(n) >= 3 and isinstance(n[0], str) and isinstance(n[2], str) and n[2].startswith("sw_"):
                nodes.append((n[0], n[2]))
            for c in n:
                if isinstance(c, list):
                    walk(c)
    walk(tree)
    seen = {}
    for name, code in nodes:
        seen.setdefault(code, name)
    mapping: dict[str, str] = {}

    def members(code: str) -> list[str]:
        syms: list[str] = []
        for p in range(1, 40):
            url = f"{SINA_LIST}?page={p}&num=100&sort=symbol&asc=1&node={code}&symbol=&_s_r_a=page"
            part = json.loads(http_get(url, SINA_REF) or "[]") or []
            syms.extend(r["symbol"] for r in part if "symbol" in r)
            if len(part) < 100:
                break
        return syms

    with ThreadPoolExecutor(4) as pool:
        futs = {pool.submit(members, code): name for code, name in seen.items()}
        for f in as_completed(futs):
            try:
                for s in f.result():
                    mapping.setdefault(s, futs[f])
            except Exception as e:
                print("industry node failed:", futs[f], e)
    print(f"industry: {len(seen)} 申万一级 nodes, {len(mapping)} stocks classified")
    return mapping


# --------------------------------------------------------------------------- daily K

def fetch_kline(sym: str, days: int) -> list[dict]:
    try:
        url = f"{SINA_KLINE}?symbol={sym}&scale=240&ma=no&datalen={days}"
        rows = json.loads(http_get(url, SINA_REF, retries=3) or "null") or []
        bars = []
        for r in rows:
            o, h, l, c = (float(r[k]) for k in ("open", "high", "low", "close"))
            v = float(r.get("volume") or 0)
            bars.append({"time": r["day"][:10], "open": o, "high": h, "low": l, "close": c,
                         "volume_lots": int(round(v / 100)), "turnover": round(v * (o + c) / 2.0, 0)})
        if bars:
            return bars
    except Exception:
        pass
    url = f"{TX_KLINE}?param={sym},day,,,{days},qfq"
    d = json.loads(http_get(url, retries=2))
    k = (d.get("data") or {}).get(sym) or {}
    rows = k.get("qfqday") or k.get("day") or []
    bars = []
    for r in rows:
        o, c, h, l, v = float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])
        bars.append({"time": r[0], "open": o, "high": h, "low": l, "close": c,
                     "volume_lots": int(round(v)), "turnover": round(v * 100 * (o + c) / 2.0, 0)})
    return bars


LIMIT = {"MAIN": 0.10, "ST": 0.10, "STAR": 0.20, "CHINEXT": 0.20, "BSE": 0.30}


def forward_adjust(bars: list[dict], board: str) -> list[dict]:
    """Remove ex-rights gaps (送转/配股) that exceed the price limit by > 2%: scale earlier bars."""
    if len(bars) < 2:
        return bars
    lim = LIMIT.get(board, 0.10)
    factor = [1.0] * len(bars)
    f = 1.0
    for i in range(len(bars) - 1, 0, -1):
        prev_c, o = bars[i - 1]["close"], bars[i]["open"]
        r = o / prev_c - 1.0 if prev_c > 0 else 0.0
        if r < -(lim + 0.02):          # gap down beyond the limit: only an ex-rights event explains it
            f *= o / prev_c
        factor[i - 1] = f
    out = []
    for b, k in zip(bars, factor):
        out.append({**b, "open": b["open"] * k, "high": b["high"] * k, "low": b["low"] * k, "close": b["close"] * k})
    return out


# --------------------------------------------------------------------------- parameters

def _ols(y: list[float], x: list[float]) -> float:
    n = len(y)
    if n < 10:
        return 1.0
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    if sxx <= 0:
        return 1.0
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / sxx


def estimate(universe: list[dict], kl: dict[str, list[dict]], window: int = 120) -> dict:
    """Fill σ / β / ADV / gap / range per stock from its own real daily bars (in place).

    Returns market-level facts: σ of the market factor, σ of each industry factor (net of the
    market), and the real average number of limit-up / limit-down closes per day."""
    # daily log returns per stock on the common calendar
    rets: dict[str, dict[str, float]] = {}
    for s in universe:
        bars = kl.get(s["symbol"]) or []
        s["n_days"] = len(bars)
        if bars and bars[-1]["close"] > 0:
            # the list's "settlement" is the close *before* the latest session when fetched after
            # the close; the last real daily bar is the reference for the next simulated day
            px = bars[-1]["close"]
            if s.get("price", 0) > 0:
                s["total_shares"] *= s["price"] / px
                s["float_shares"] *= s["price"] / px
            s["prev_close"] = px
        bars = forward_adjust(bars, s["board"])[-(window + 1):]
        r = {}
        for a, b in zip(bars, bars[1:]):
            if a["close"] > 0 and b["close"] > 0:
                r[b["time"]] = math.log(b["close"] / a["close"])
        rets[s["symbol"]] = r
        s["_bars"] = bars
    dates = sorted({d for r in rets.values() for d in r})[-window:]
    # cap-weighted market and industry factors (excluding the stock itself for its industry)
    cap = {s["symbol"]: max(1.0, s["float_shares"] * s["prev_close"]) for s in universe}
    mkt = {}
    for d in dates:
        num = den = 0.0
        for s in universe:
            v = rets[s["symbol"]].get(d)
            if v is not None and abs(v) < 0.35:
                w = math.sqrt(cap[s["symbol"]])
                num += w * v
                den += w
        mkt[d] = num / den if den else 0.0
    ind_sum: dict[tuple[str, str], list[float]] = {}
    for s in universe:
        for d, v in rets[s["symbol"]].items():
            if abs(v) < 0.35:
                w = math.sqrt(cap[s["symbol"]])
                acc = ind_sum.setdefault((s["industry"], d), [0.0, 0.0])
                acc[0] += w * v
                acc[1] += w
    facts: dict = {"market_sigma": round(statistics.pstdev(list(mkt.values())), 5) if len(mkt) > 5 else 0.009}
    ind_sig: dict[str, float] = {}
    for name in sorted({s["industry"] for s in universe}):
        xs = [ind_sum[(name, d)][0] / ind_sum[(name, d)][1] - mkt[d]
              for d in dates if (name, d) in ind_sum and ind_sum[(name, d)][1] > 0]
        ind_sig[name] = round(statistics.pstdev(xs), 5) if len(xs) > 5 else 0.008
    facts["industry_sigma"] = ind_sig
    # real limit-up / limit-down closes per day over the window (calibration target for L0)
    lu = {d: 0 for d in dates}
    ld = {d: 0 for d in dates}
    for s in universe:
        bars = s["_bars"]
        lim = LIMIT.get(s["board"], 0.10)
        for a, b in zip(bars, bars[1:]):
            if b["time"] in lu and a["close"] > 0:
                if b["close"] >= round(a["close"] * (1 + lim), 2) - 0.005:
                    lu[b["time"]] += 1
                elif b["close"] <= round(a["close"] * (1 - lim), 2) + 0.005:
                    ld[b["time"]] += 1
    if dates:
        facts["limit_up_per_day"] = round(statistics.mean(lu.values()), 1)
        facts["limit_down_per_day"] = round(statistics.mean(ld.values()), 1)
    for s in universe:
        sym = s["symbol"]
        r = rets[sym]
        ds = [d for d in dates if d in r and abs(r[d]) < 0.35]
        y = [r[d] for d in ds]
        bars = s.pop("_bars")
        if len(y) >= 15:
            sd = statistics.pstdev(y)
            xm = [mkt[d] for d in ds]
            bm = max(0.1, min(2.5, _ols(y, xm)))
            res = [a - bm * b for a, b in zip(y, xm)]
            w = math.sqrt(cap[sym])
            xi = []
            for d in ds:
                acc = ind_sum.get((s["industry"], d), [0.0, 0.0])
                num, den = acc[0] - w * r[d], acc[1] - w
                xi.append(num / den - mkt[d] if den > 0 else 0.0)
            bi = max(0.0, min(2.0, _ols(res, xi))) if any(abs(v) > 0 for v in xi) else 0.0
            idio = [a - bi * b for a, b in zip(res, xi)]
            s["sigma"] = round(max(0.004, min(0.12, sd)), 5)
            s["beta_m"] = round(bm, 3)
            s["beta_i"] = round(bi, 3)
            s["sigma_idio"] = round(max(0.002, statistics.pstdev(idio)), 5)
        else:                                   # new listing: board-typical defaults (ASSUMPTION)
            s["sigma"] = {"MAIN": 0.03, "ST": 0.03, "STAR": 0.05, "CHINEXT": 0.05, "BSE": 0.06}[s["board"]]
            s["beta_m"], s["beta_i"], s["sigma_idio"] = 1.0, 0.5, s["sigma"] * 0.8
        last = bars[-20:] if bars else []
        vols = [b["volume_lots"] * 100 for b in last if b["volume_lots"] > 0]
        # mean (not median) so that the simulated whole-market turnover matches the real total
        s["adv"] = round(statistics.mean(vols), 0) if vols else round(s["float_shares"] * s["turnover_pct"] / 100.0, 0)
        s["lu_last"] = int(len(bars) >= 2 and bars[-1]["close"] >= round(bars[-2]["close"] * (1 + LIMIT.get(s["board"], 0.10)) + 1e-9, 2) - 0.005)
        s["ld_last"] = int(len(bars) >= 2 and bars[-1]["close"] <= round(bars[-2]["close"] * (1 - LIMIT.get(s["board"], 0.10)) + 1e-9, 2) + 0.005)
        gaps, rngs, ups = [], [], 0
        lim = LIMIT.get(s["board"], 0.10)
        for a, b in zip(bars, bars[1:]):
            pc = a["close"]
            if pc <= 0:
                continue
            gaps.append(abs(b["open"] / pc - 1.0))
            rngs.append((b["high"] - b["low"]) / pc)
            if b["close"] >= pc * (1 + lim) - 0.011:
                ups += 1
        s["gap"] = round(statistics.mean(gaps), 5) if gaps else 0.006
        s["range"] = round(statistics.mean(rngs), 5) if rngs else 2.5 * s["sigma"]
        s["limit_ups"] = ups
        s["hot"] = int(ups >= 3 or (s["turnover_pct"] >= 12.0))
    return facts


INDEX_SYMS = ["sh000001", "sz399001", "sz399006", "sh000688", "bj899050", "sh000300", "sh000016", "sh000905", "sh000852"]


def fetch_indices(days: int) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for sym in INDEX_SYMS:
        try:
            url = f"{SINA_KLINE}?symbol={sym}&scale=240&ma=no&datalen={days}"
            rows = json.loads(http_get(url, SINA_REF) or "null") or []
            out[sym] = [{"time": r["day"][:10], "open": float(r["open"]), "high": float(r["high"]),
                         "low": float(r["low"]), "close": float(r["close"]),
                         "volume_lots": int(float(r.get("volume") or 0) / 100), "turnover": 0.0} for r in rows]
        except Exception as e:
            print("index kline failed:", sym, e)
    return out


def fetch_hs300() -> list[str]:
    syms: list[str] = []
    for p in range(1, 5):
        url = f"{SINA_LIST}?page={p}&num=100&sort=symbol&asc=1&node=hs300&symbol=&_s_r_a=page"
        part = json.loads(http_get(url, SINA_REF) or "[]") or []
        syms.extend(r["symbol"] for r in part if "symbol" in r)
        if len(part) < 100:
            break
    return syms


# --------------------------------------------------------------------------- main

FIELDS = ["symbol", "name", "board", "industry", "prev_close", "total_shares", "float_shares",
          "sigma", "beta_m", "beta_i", "sigma_idio", "adv", "gap", "range", "turnover_pct",
          "limit_ups", "hot", "n_days", "py", "lu_last", "ld_last"]


def session_date(histories):
    """Use the most widely represented last session, not a lone later IPO."""
    dates = Counter(bars[-1]["time"] for bars in histories.values() if bars)
    return max(dates, key=lambda day: (dates[day], day), default="")


def _cached(path):
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
        return rows if rows and isinstance(rows, list) and rows[-1].get("time") else []
    except (OSError, ValueError, AttributeError):
        return []


def _needs_refresh(bars, target, age_seconds):
    # Restoring a CI cache changes mtimes even if every bar is a day old.
    return not bars or (bars[-1]["time"] < target if target else age_seconds >= 12 * 3600)


def _prefer_bars(saved, incoming):
    if not incoming or (saved and (incoming[-1]["time"] < saved[-1]["time"] or
                                   (incoming[-1]["time"] == saved[-1]["time"] and len(incoming) < len(saved)))):
        return saved
    return incoming


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=250)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0, help="only the first N stocks (testing)")
    ap.add_argument("--no-klines", action="store_true", help="reuse cached klines only")
    ap.add_argument("--out", default=str(OUT_DIR))
    args = ap.parse_args()
    out_dir = Path(args.out)
    kl_dir = out_dir / "klines"
    kl_dir.mkdir(parents=True, exist_ok=True)

    try:
        rows = fetch_list_sina()
        if len(rows) < 4000:
            raise RuntimeError("sina list too short")
    except Exception as e:
        print("sina list failed:", e, "→ eastmoney")
        rows = fetch_list_em()
    try:
        ind = fetch_sw_industries()
    except Exception as e:
        print("industry fetch failed:", e)
        ind = {}

    universe: list[dict] = []
    seen = set()
    for r in rows:
        sym = r["symbol"].lower()
        if sym in seen:
            continue
        bo = board_of(sym, r["name"])
        if bo is None:
            continue
        seen.add(sym)
        ex, board = bo
        universe.append({**r, "symbol": sym, "exchange": ex, "board": board,
                         "industry": ind.get(sym, "其他"), "py": initials(r["name"])})
    if args.limit:
        universe = universe[:args.limit]
    print(f"universe: {len(universe)} A shares "
          f"({sum(1 for s in universe if s['board'] == 'ST')} ST, "
          f"{sum(1 for s in universe if s['board'] == 'BSE')} 北交所, "
          f"{sum(1 for s in universe if s['board'] == 'STAR')} 科创板, "
          f"{sum(1 for s in universe if s['board'] == 'CHINEXT')} 创业板)")

    idx = fetch_indices(args.days)
    target = session_date(idx)
    kl: dict[str, list[dict]] = {}
    todo = []
    for s in universe:
        p = kl_dir / f"{s['symbol']}.json"
        cached = _cached(p) if p.exists() else []
        if cached:
            kl[s["symbol"]] = cached
            if not _needs_refresh(cached, target, time.time() - p.stat().st_mtime):
                continue
        if not args.no_klines:
            todo.append(s["symbol"])
    t0 = time.time()
    fails = 0
    with ThreadPoolExecutor(args.workers) as pool:
        futs = {pool.submit(fetch_kline, sym, args.days): sym for sym in todo}
        for i, f in enumerate(as_completed(futs), 1):
            sym = futs[f]
            try:
                bars = _prefer_bars(kl.get(sym, []), f.result())
                if not bars or bars is kl.get(sym):
                    fails += 1
                    continue
                file = kl_dir / f"{sym}.json"
                tmp = file.with_suffix(".tmp")
                tmp.write_text(json.dumps(bars, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                tmp.replace(file)
                kl[sym] = bars
            except Exception:
                fails += 1
            if i % 500 == 0:
                print(f"  klines {i}/{len(todo)}  {time.time() - t0:.0f}s  fails={fails}", flush=True)
    print(f"klines: fetched {len(todo) - fails}/{len(todo)} in {time.time() - t0:.0f}s, cached {len(kl)}")

    asof = session_date(kl)
    if not asof:
        raise RuntimeError("没有可用日线，保留原有快照")
    coverage = Counter(bars[-1]["time"] for bars in kl.values() if bars)
    print(f"session {asof}: {coverage[asof]}/{len(universe)} stocks, index target {target or 'unknown'}")
    # Keep an outlying later bar in the cache for the next run, not in today's calibration.
    kl = {s: [b for b in rows if b["time"] <= asof] for s, rows in kl.items()}
    universe = [s for s in universe if s["symbol"] not in kl or kl[s["symbol"]]]
    facts = estimate(universe, kl)
    industries = sorted({s["industry"] for s in universe})
    idx = {s: [b for b in bars if b["time"] <= asof] for s, bars in idx.items()}
    idx = {s: rows for s, rows in idx.items() if rows}
    if idx:
        (out_dir / "indices.json").write_text(json.dumps(idx, ensure_ascii=False, separators=(",", ":")),
                                              encoding="utf-8")
    try:
        hs300 = fetch_hs300()
    except Exception as e:
        print("hs300 list failed:", e)
        hs300 = []
    last_idx = ", ".join(f"{k} {v[-1]['close']}" for k, v in idx.items() if v)
    print(f"indices: {last_idx}; hs300 members {len(hs300)}")
    print(f"facts: market σ {facts.get('market_sigma')}, limit-up/day {facts.get('limit_up_per_day')}, "
          f"limit-down/day {facts.get('limit_down_per_day')}")
    table = []
    for s in universe:
        row = []
        for k in FIELDS:
            v = s.get(k)
            if k == "industry":
                v = industries.index(v)
            elif isinstance(v, float):
                v = round(v, 6) if abs(v) < 1e4 else round(v, 0)
            row.append(v)
        table.append(row)
    snap = {
        "version": 1,
        "built_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "trade_date": asof, "last_bar_counts": dict(sorted(coverage.items())),
        "source": "新浪 hs_a 列表 + 新浪申万一级行业 + 新浪/腾讯日K（近 %d 个交易日）" % args.days,
        "fields": FIELDS,
        "industries": industries,
        "market_sigma": facts.get("market_sigma"),
        "industry_sigma": [facts.get("industry_sigma", {}).get(n, 0.008) for n in industries],
        "limit_up_per_day": facts.get("limit_up_per_day"),
        "limit_down_per_day": facts.get("limit_down_per_day"),
        "hs300": hs300,
        "rows": table,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "universe.json").write_text(json.dumps(snap, ensure_ascii=False, separators=(",", ":")),
                                           encoding="utf-8")
    size = (out_dir / "universe.json").stat().st_size / 1024
    print(f"wrote {out_dir / 'universe.json'} ({len(table)} stocks, {size:.0f} KB)")


if __name__ == "__main__":
    sys.exit(main())
