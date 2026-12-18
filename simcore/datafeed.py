"""Real market data on demand (local server): one stock's daily K when it is first opened.

The whole-market snapshot (data/universe/universe.json) is in the repository; the daily K of a
stock that is not cached locally is fetched once (新浪, fallback 腾讯) and cached in
data/universe/klines/<sym>.json — one small request per stock instead of downloading 5,000+.
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
SINA_KLINE = "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
TX_KLINE = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
_failed: set[str] = set()


def _get(url: str, timeout: float = 4.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://finance.sina.com.cn"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def fetch_daily(sym: str, days: int = 250) -> list[dict]:
    """Daily bars in the cache format (time/open/high/low/close/volume_lots/turnover); [] if offline."""
    if sym in _failed or sym.startswith("us"):
        return []
    rows: list[dict] = []
    try:
        data = json.loads(_get(f"{SINA_KLINE}?symbol={sym}&scale=240&ma=no&datalen={days}") or "null") or []
        for r in data:
            o, h, l, c = (float(r[k]) for k in ("open", "high", "low", "close"))
            v = float(r.get("volume") or 0)
            rows.append({"time": r["day"][:10], "open": o, "high": h, "low": l, "close": c,
                         "volume_lots": int(round(v / 100)), "turnover": round(v * (o + c) / 2.0, 0)})
    except Exception:
        rows = []
    if not rows:
        try:
            d = json.loads(_get(f"{TX_KLINE}?param={sym},day,,,{days},qfq"))
            k = (d.get("data") or {}).get(sym) or {}
            for r in k.get("qfqday") or k.get("day") or []:
                o, c, h, l, v = float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])
                rows.append({"time": r[0], "open": o, "high": h, "low": l, "close": c,
                             "volume_lots": int(round(v)), "turnover": round(v * 100 * (o + c) / 2.0, 0)})
        except Exception:
            rows = []
    if not rows:
        _failed.add(sym)
        return []
    try:
        p = DATA_DIR / "universe" / "klines" / f"{sym}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    except OSError:
        pass
    return rows


EM_F10 = "https://emweb.securities.eastmoney.com/PC_HSF10"
_f10_failed: set[str] = set()


def fetch_f10(sym: str) -> dict:
    """One stock's F10 股东资料 on demand (local server), cached in data/holders/<sym>.json."""
    if sym in _f10_failed or sym.startswith("us"):
        return {}
    code = sym[:2].upper() + sym[2:]
    try:
        sh = json.loads(_get(f"{EM_F10}/ShareholderResearch/PageAjax?code={code}", timeout=4.0) or "{}")
    except Exception:
        _f10_failed.add(sym)
        return {}
    top = [{"rank": r.get("HOLDER_RANK"), "name": r.get("HOLDER_NAME"), "type": r.get("HOLDER_TYPE"),
            "shares": r.get("HOLD_NUM"), "pct": round(float(r.get("FREE_HOLDNUM_RATIO") or 0.0), 4),
            "change": r.get("HOLD_NUM_CHANGE")} for r in (sh.get("sdltgd") or [])]
    g0 = (sh.get("gdrs") or [{}])[0]
    ctrl = (sh.get("sjkzr") or [{}])[0]
    if not top and not g0:
        _f10_failed.add(sym)
        return {}
    rec = {"symbol": sym, "source": "东方财富F10（股东研究，按需抓取）",
           "holders_count": g0.get("HOLDER_TOTAL_NUM"), "holders_count_date": (g0.get("END_DATE") or "")[:10],
           "holders_count_change_pct": g0.get("TOTAL_NUM_RATIO"), "hold_focus": g0.get("HOLD_FOCUS"),
           "controller": ctrl.get("HOLDER_NAME"), "controller_ratio": ctrl.get("HOLD_RATIO"),
           "top_float_holders": top}
    try:
        p = DATA_DIR / "holders" / f"{sym}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    return rec

