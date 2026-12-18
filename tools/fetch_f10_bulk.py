"""F10 股东资料 for the whole market in bulk (东方财富数据中心, ~130 requests).

  * 十大流通股东：RPT_F10_EH_FREEHOLDERS, latest quarter-end with full coverage
  * 股东户数：RPT_HOLDERNUMLATEST (latest per stock)

Output: data/universe/f10/shard_XX.json (64 shards, same hashing as the daily-K shards)
        {symbol: {"top_float_holders": [...], "holders_count": n, "holders_count_date": d,
                  "holders_count_change_pct": x, "f10_date": quarter_end, "source": ...}}
Usage:  python tools/fetch_f10_bulk.py [--quarter 2026-09-30]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "universe" / "f10"
API = "https://datacenter-web.eastmoney.com/api/data/v1/get"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
N_SHARDS = 64


def shard_of(sym: str) -> int:
    return zlib.crc32(sym.encode("ascii")) % N_SHARDS


def _get(params: dict, tries: int = 3) -> dict:
    url = f"{API}?{urllib.parse.urlencode(params)}"
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://data.eastmoney.com/"})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except Exception as e:                  # noqa: BLE001
            if k == tries - 1:
                print("request failed:", e, file=sys.stderr)
            time.sleep(1.5 * (k + 1))
    return {}


def _sym(secucode: str) -> str:
    code, ex = secucode.split(".")
    return ex.lower() + code


def last_quarter_end(today: dt.date) -> str:
    q = [(3, 31), (6, 30), (9, 30), (12, 31)]
    cands = [dt.date(today.year, m, d) for m, d in q] + [dt.date(today.year - 1, m, d) for m, d in q]
    # reports for a quarter are complete about 1-2 months after it ends
    ok = [c for c in cands if (today - c).days >= 50]
    return max(ok).isoformat()


MAX_PAGES = 100          # the data center refuses pageNumber > 100 ("服务器繁忙")


def _free_holder_pages(quarter: str, order: str, first: int, last: int, out: dict[str, dict[int, dict]]) -> int:
    cols = "SECUCODE,END_DATE,HOLDER_RANK,HOLDER_NAME,HOLDER_TYPE,HOLD_NUM,FREE_HOLDNUM_RATIO,HOLD_NUM_CHANGE"
    pages = last
    page = first
    while page <= min(pages, last):
        d = _get({"reportName": "RPT_F10_EH_FREEHOLDERS", "columns": cols,
                  "filter": f"(END_DATE='{quarter}')", "pageNumber": page, "pageSize": 500,
                  "sortColumns": "SECUCODE,HOLDER_RANK", "sortTypes": f"{order},1"})
        res = d.get("result") or {}
        pages = int(res.get("pages") or 0) if page == first else pages
        for r in res.get("data") or []:
            try:
                sym = _sym(r["SECUCODE"])
            except Exception:
                continue
            if sym[:2] not in ("sh", "sz", "bj"):
                continue
            rank = int(r.get("HOLDER_RANK") or 99)
            out.setdefault(sym, {})[rank] = {
                "rank": rank, "name": r.get("HOLDER_NAME"), "type": r.get("HOLDER_TYPE"),
                "shares": r.get("HOLD_NUM"), "pct": round(float(r.get("FREE_HOLDNUM_RATIO") or 0.0), 4),
                "change": r.get("HOLD_NUM_CHANGE")}
        page += 1
        time.sleep(0.15)
    return pages


def fetch_free_holders(quarter: str) -> dict[str, list[dict]]:
    """Top-10 float holders of every stock for one quarter.  The whole quarter is ~56k rows (114
    pages of 500) but only 100 pages can be read, so the tail is read again in descending order."""
    got: dict[str, dict[int, dict]] = {}
    pages = _free_holder_pages(quarter, "1", 1, MAX_PAGES, got)
    if pages > MAX_PAGES:
        _free_holder_pages(quarter, "-1", 1, min(MAX_PAGES, pages - MAX_PAGES + 1), got)
    out = {sym: [v[k] for k in sorted(v)] for sym, v in got.items()}
    print(f"free holders {quarter}: {len(out)} stocks, {pages} pages")
    return out


def fetch_holder_counts() -> dict[str, dict]:
    out: dict[str, dict] = {}
    page, pages = 1, 1
    cols = "SECUCODE,HOLDER_NUM,HOLDER_NUM_RATIO,END_DATE,AVG_HOLD_NUM,TOTAL_A_SHARES"
    while page <= pages:
        d = _get({"reportName": "RPT_HOLDERNUMLATEST", "columns": cols, "pageNumber": page, "pageSize": 500,
                  "sortColumns": "SECUCODE", "sortTypes": "1"})
        res = d.get("result") or {}
        pages = min(MAX_PAGES, int(res.get("pages") or pages))
        for r in res.get("data") or []:
            try:
                sym = _sym(r["SECUCODE"])
            except Exception:
                continue
            if sym[:2] not in ("sh", "sz", "bj"):
                continue
            out[sym] = {"holders_count": r.get("HOLDER_NUM"), "holders_count_date": str(r.get("END_DATE") or "")[:10],
                        "holders_count_change_pct": r.get("HOLDER_NUM_RATIO"), "avg_hold_shares": r.get("AVG_HOLD_NUM"),
                        "total_a_shares": r.get("TOTAL_A_SHARES")}
        page += 1
        time.sleep(0.15)
    print(f"holder counts: {len(out)} stocks")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quarter", default=None)
    args = ap.parse_args()
    quarter = args.quarter or last_quarter_end(dt.date.today())
    fh = fetch_free_holders(quarter)
    hc = fetch_holder_counts()
    if not fh and not hc:
        print("nothing fetched; keeping existing files")
        return
    # merge into the existing snapshot: a partial fetch (new quarter not fully reported yet, a
    # failed page) only refreshes what it got and never wipes older data
    shards: dict[int, dict] = {}
    for k in range(N_SHARDS):
        try:
            old = json.loads((OUT / f"shard_{k:02d}.json").read_text(encoding="utf-8"))
        except Exception:
            old = {}
        shards[k] = {s: v for s, v in old.items() if s[:2] in ("sh", "sz", "bj")}   # A shares only
    for sym in set(fh) | set(hc):
        rec = shards.setdefault(shard_of(sym), {}).setdefault(sym, {})
        rec["source"] = "东方财富数据中心（十大流通股东、股东户数）"
        if fh.get(sym):
            rec["f10_date"] = quarter
            rec["top_float_holders"] = fh[sym][:10]
        rec.setdefault("top_float_holders", [])
        rec.setdefault("f10_date", quarter)
        rec.update(hc.get(sym, {}))
    OUT.mkdir(parents=True, exist_ok=True)
    for k in range(N_SHARDS):
        (OUT / f"shard_{k:02d}.json").write_text(json.dumps(shards.get(k, {}), ensure_ascii=False,
                                                            separators=(",", ":")), encoding="utf-8")
    total = sum(len(v) for v in shards.values())
    print(f"wrote {total} stocks into {N_SHARDS} shards under {OUT}")


if __name__ == "__main__":
    main()
