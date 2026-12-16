"""Fetch real-market reference data used for calibration and holder structure.

* 5-minute bars (新浪财经 K 线接口, last ~1023 bars ≈ 21 trading days)
    → data/real_intraday/<sym>_5m.json
* Shareholder structure and company facts (东方财富 F10: 股东研究 / 公司概况 / 股本结构 / 主要指标 / 分红融资)
    → data/holders/<sym>.json

Only public market data is requested; no user or account information is sent.

    python tools/fetch_real_data.py            # all symbols in the universe
    python tools/fetch_real_data.py sz000001   # one symbol
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from simcore.universe import SEED  # noqa: E402

DATA = ROOT / "data"
UA = "Mozilla/5.0"


def _get(url: str, timeout: int = 25) -> str:
    out = subprocess.run(["curl", "-s", "-m", str(timeout), "-A", UA, url], capture_output=True, text=True)
    return out.stdout


def _json(url: str):
    for attempt in range(3):
        txt = _get(url)
        try:
            return json.loads(txt)
        except ValueError:
            time.sleep(1.5 * (attempt + 1))
    return None


def fetch_5m(sym: str) -> int:
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
           f"?symbol={sym}&scale=5&ma=no&datalen=1023")
    rows = _json(url) or []
    bars = [[r["day"], float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]), float(r["volume"])]
            for r in rows]
    if not bars:
        return 0
    out = DATA / "real_intraday"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{sym}_5m.json").write_text(json.dumps({
        "symbol": sym, "source": "新浪财经 5分钟K线 (money.finance.sina.com.cn CN_MarketData.getKLineData)",
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "fields": ["time", "open", "high", "low", "close", "volume_shares"], "bars": bars,
    }, ensure_ascii=False), encoding="utf-8")
    return len(bars)


def _d(x):
    return x[:10] if isinstance(x, str) else None


def fetch_holders(sym: str) -> dict:
    code = sym[:2].upper() + sym[2:]
    base = "https://emweb.securities.eastmoney.com/PC_HSF10"
    sh = _json(f"{base}/ShareholderResearch/PageAjax?code={code}") or {}
    cs = _json(f"{base}/CompanySurvey/PageAjax?code={code}") or {}
    st = _json(f"{base}/CapitalStockStructure/PageAjax?code={code}") or {}
    fi = _json(f"{base}/NewFinanceAnalysis/ZYZBAjaxNew?type=0&code={code}") or {}
    bf = _json(f"{base}/BonusFinancing/PageAjax?code={code}") or {}
    gdrs = sh.get("gdrs") or []
    g0 = gdrs[0] if gdrs else {}
    fx = (cs.get("fxxg") or [{}])[0]
    jb = (cs.get("jbzl") or [{}])[0]
    gb = (st.get("gbjg") or [{}])[0]
    f0 = (fi.get("data") or [{}])[0]
    ctrl = (sh.get("sjkzr") or [{}])[0]
    top = []
    for r in sh.get("sdltgd") or []:
        top.append({"rank": r.get("HOLDER_RANK"), "name": r.get("HOLDER_NAME"), "type": r.get("HOLDER_TYPE"),
                    "shares": r.get("HOLD_NUM"), "pct": round(float(r.get("FREE_HOLDNUM_RATIO") or 0.0), 4),
                    "change": r.get("HOLD_NUM_CHANGE")})
    top10 = []
    for r in sh.get("sdgd") or []:
        top10.append({"rank": r.get("HOLDER_RANK"), "name": r.get("HOLDER_NAME"), "shares": r.get("HOLD_NUM"),
                      "pct": round(float(r.get("HOLD_NUM_RATIO") or 0.0), 4), "type": r.get("SHARES_TYPE")})
    jg = (sh.get("jgcc") or [])
    org_ratio = None
    for r in jg:
        if r.get("ORG_TYPE") == "00":          # 合计
            org_ratio = r.get("TOTAL_SHARES_RATIO")
    lifts = []
    for r in (st.get("xsjj") or sh.get("xsjj") or []):
        lifts.append({"date": _d(r.get("LIFT_DATE") or r.get("FREE_DATE")),
                      "shares": r.get("LIFT_NUM") or r.get("FREE_SHARES_NUM") or r.get("ABLE_FREE_SHARES"),
                      "type": r.get("LIFT_TYPE") or r.get("FREE_SHARES_TYPE")})
    divs = []
    for r in (bf.get("fhyx") or [])[:12]:
        divs.append({"date": _d(r.get("NOTICE_DATE") or r.get("EX_DIVIDEND_DATE")), "plan": r.get("IMPL_PLAN_PROFILE"),
                     "progress": r.get("ASSIGN_PROGRESS")})
    rec = {
        "symbol": sym, "source": "东方财富F10（股东研究/公司概况/股本结构/主要指标/分红融资）",
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "name": jb.get("SECURITY_NAME_ABBR"), "industry": jb.get("EM2016"),
        "listing_date": _d(fx.get("LISTING_DATE")), "ipo_price": fx.get("ISSUE_PRICE"),
        "total_shares": gb.get("TOTAL_SHARES"), "float_a_shares": gb.get("LISTED_A_SHARES") or gb.get("UNLIMITED_SHARES"),
        "limited_shares": gb.get("LIMITED_SHARES"),
        "bps": f0.get("BPS"), "eps": f0.get("EPSJB"), "report": f0.get("REPORT_DATE_NAME"),
        "holders_count": g0.get("HOLDER_TOTAL_NUM"), "holders_count_date": _d(g0.get("END_DATE")),
        "holders_count_change_pct": g0.get("TOTAL_NUM_RATIO"), "avg_free_shares": g0.get("AVG_FREE_SHARES"),
        "hold_focus": g0.get("HOLD_FOCUS"),
        "holders_count_history": [{"date": _d(r.get("END_DATE")), "count": r.get("HOLDER_TOTAL_NUM"),
                                   "price": r.get("PRICE")} for r in gdrs],
        "controller": ctrl.get("HOLDER_NAME"), "controller_ratio": ctrl.get("HOLD_RATIO"),
        "top_float_holders": top, "top_holders": top10, "org_ratio_pct": org_ratio,
        "lifts": lifts, "dividends": divs,
    }
    out = DATA / "holders"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{sym}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    return rec


def main(argv: list[str]) -> None:
    syms = argv or [s[0] for s in SEED]
    for s in syms:
        n = fetch_5m(s)
        h = fetch_holders(s)
        print(f"{s} 5m bars={n:5d}  holders={h.get('holders_count')}  top_float={len(h.get('top_float_holders', []))}"
              f"  ipo={h.get('ipo_price')}  bps={h.get('bps')}  ctrl={h.get('controller')}")
        time.sleep(0.4)


if __name__ == "__main__":
    main(sys.argv[1:])
