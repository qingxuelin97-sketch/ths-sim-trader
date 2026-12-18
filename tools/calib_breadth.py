"""Whole-market breadth and limit calibration using the real engine's market process.

tools/calib_l0.py drives the whole-market layer with its own simplified market factor; this tool
runs the actual SimEngine (volatility regime, shared regime shock, industry moves, index books)
with no full order books, and compares day by day with real daily K (data/universe/klines):

  * up-share of stocks by SSE-index move bucket (e.g. 上证 −0.7%…−0.3% → real ≈31% up)
  * cross-sectional mean and s.d. of daily returns by bucket
  * limit-up / limit-down closes per day by board

Usage:  python tools/calib_breadth.py --days 10 --seed 1 [--real]  (prints JSON lines per sim day;
        --real prints the real bucket table)
"""
from __future__ import annotations

import argparse
import glob
import json
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from simcore import rules as R  # noqa: E402

BUCKETS = ((-0.03, -0.012), (-0.012, -0.007), (-0.007, -0.003), (-0.003, 0.003), (0.003, 0.007),
           (0.007, 0.012), (0.012, 0.03))
LIM = {"MAIN": 0.10, "ST": 0.10, "STAR": 0.20, "CHINEXT": 0.20, "BSE": 0.30}


def bucket(r: float) -> str:
    for lo, hi in BUCKETS:
        if lo <= r < hi:
            return f"{lo * 100:+.1f}..{hi * 100:+.1f}"
    return "other"


def _bars(pages_ref: str | None):
    if pages_ref:
        # Read an immutable Pages snapshot without replacing a local market cache.
        import re
        if not re.fullmatch("[a-fA-F0-9]{40}", pages_ref):
            raise ValueError("--pages-ref requires a full local commit SHA")
        for i in range(64):
            raw = subprocess.check_output(["git", "show", f"{pages_ref}:data/klines/shard_{i:02d}.json"], cwd=ROOT)
            for sym, bars in json.loads(raw).items():
                yield sym, [{"time": b[0], "close": b[4]} for b in bars]
    else:
        for f in glob.glob(str(ROOT / "data" / "universe" / "klines" / "*.json")):
            path = Path(f)
            try:
                yield path.stem, json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue


def real_days(pages_ref: str | None = None) -> list[dict]:
    idx = json.loads((ROOT / "data" / "universe" / "indices.json").read_text(encoding="utf-8"))
    uni = json.loads((ROOT / "data" / "universe" / "universe.json").read_text(encoding="utf-8"))
    F = uni["fields"]
    board = {r[F.index("symbol")].lower(): r[F.index("board")] for r in uni["rows"]}

    def ret_map(sym: str) -> dict[str, float]:
        rows = idx[sym]
        return {b["time"]: b["close"] / a["close"] - 1 for a, b in zip(rows, rows[1:])}
    sse, cyb = ret_map("sh000001"), ret_map("sz399006")
    per_day: dict[str, list] = {}
    for sym, bars in _bars(pages_ref):
        b_ = board.get(sym)
        if b_ is None:
            continue
        prev_ld = prev_lu = False
        for a, b in zip(bars, bars[1:]):
            d = b["time"]
            if d not in sse or a["close"] <= 0:
                prev_ld = prev_lu = False
                continue
            r = b["close"] / a["close"] - 1
            lim = LIM[b_] if b_ != "ST" else (0.05 if d < "2026-07-06" else 0.10)   # ST ±10% from 2026-07-06
            lu = b["close"] >= round(a["close"] * (1 + lim) + 1e-9, 2) - 0.005
            ld = b["close"] <= round(a["close"] * (1 - lim) + 1e-9, 2) + 0.005
            per_day.setdefault(d, []).append((r, lu, ld, b_, prev_ld, prev_lu))
            prev_ld, prev_lu = ld, lu
    out = []
    for d, rows in per_day.items():
        if len(rows) < 3000:
            continue
        rs = np.array([x[0] for x in rows])
        keep = np.abs(rs) < 0.35                        # drop ex-rights artefacts in unadjusted bars
        main = np.array([x[3] == "MAIN" for x in rows]) & keep
        big = {"main_gt5": float((np.abs(rs[main]) > 0.05).mean()), "main_gt7": float((np.abs(rs[main]) > 0.07).mean())}
        rs = rs[keep]
        out.append({"date": d, "sse": sse[d], "cyb": cyb.get(d, 0.0), "up": float((rs > 0).mean()),
                    "mean": float(rs.mean()), "sd": float(rs.std()),
                    "lu": sum(1 for x in rows if x[1]), "ld": sum(1 for x in rows if x[2]),
                    "ld_by_board": {b_: sum(1 for x in rows if x[2] and x[3] == b_) for b_ in LIM},
                    "lu_by_board": {b_: sum(1 for x in rows if x[1] and x[3] == b_) for b_ in LIM},
                    "ld_prev": sum(1 for x in rows if x[4]), "ld_cont": sum(1 for x in rows if x[4] and x[2]),
                    "lu_prev": sum(1 for x in rows if x[5]), "lu_cont": sum(1 for x in rows if x[5] and x[1]),
                    "ld_fresh_main": sum(1 for x in rows if x[2] and not x[4] and x[3] == "MAIN"), **big})
    return out


def sim_days(days: int, seed: int) -> list[dict]:
    from simcore.engine import SimEngine
    eng = SimEngine(seed=seed, load_state=False, state_file=None, symbols=["sz000001"], whole_market=True)
    eng.game_events = False          # calibration measures the market, not game events
    # whole-market layer only: drop the one full order book
    eng.markets.clear()
    eng.user_agents.clear()
    eng.l0.l1[:] = False
    eng._seed_syms = set()
    wm = eng.l0
    out = []
    for _ in range(days):
        pc = wm.pc.copy()
        up, dn = wm.up.copy(), wm.dn.copy()
        p_ld, p_lu = wm.ld_prev.copy(), wm.lu_prev.copy()
        idx0 = {i["symbol"]: i["prev_close"] for i in eng.index_state}
        eng.run_until(R.DAY_END - 1.0)
        r = wm.last / pc - 1.0
        traded = ~np.isnan(wm.open)
        rs = r[traded]
        mm = traded & np.array([b == "MAIN" for b in wm.board])
        big = {"main_gt5": float((np.abs(r[mm]) > 0.05).mean()), "main_gt7": float((np.abs(r[mm]) > 0.07).mean())}
        idx = {i["symbol"]: i["last"] / idx0[i["symbol"]] - 1.0 for i in eng.index_state}
        lu = traded & (wm.last >= up - 1e-9) & ~wm.no_limit
        ld = traded & (wm.last <= dn + 1e-9) & ~wm.no_limit
        out.append({"date": eng.date, "sse": idx["sh000001"], "cyb": idx["sz399006"], "up": float((rs > 0).mean()),
                    "mean": float(rs.mean()), "sd": float(rs.std()), "lu": int(lu.sum()), "ld": int(ld.sum()),
                    "ld_by_board": {b_: int((ld & np.array([b == b_ for b in wm.board])).sum()) for b_ in LIM},
                    "lu_by_board": {b_: int((lu & np.array([b == b_ for b in wm.board])).sum()) for b_ in LIM},
                    "ld_prev": int(p_ld.sum()), "ld_cont": int((p_ld & ld).sum()),
                    "lu_prev": int(p_lu.sum()), "lu_cont": int((p_lu & lu).sum()),
                    "ld_fresh_main": int((ld & ~p_ld & np.array([b == "MAIN" for b in wm.board])).sum()), **big})
        eng.run_until(R.DAY_END)
        eng.next_day()
    return out


def table(rows: list[dict], title: str) -> None:
    if not rows:
        raise SystemExit("没有可用样本，请检查日 K 缓存、Pages 快照和日期范围")
    print(title)
    print(f"{'上证区间':>14s} {'天数':>4s} {'上涨占比':>8s} {'等权均值':>8s} {'截面sd':>7s} {'涨停':>6s} {'跌停':>6s}")
    for lo, hi in BUCKETS:
        sel = [x for x in rows if lo <= x["sse"] < hi]
        if not sel:
            continue
        m = lambda k: statistics.mean(x[k] for x in sel)
        print(f"{lo * 100:+6.1f}..{hi * 100:+5.1f}% {len(sel):4d} {m('up') * 100:7.0f}% {m('mean') * 100:7.2f}% "
              f"{m('sd') * 100:6.2f}% {m('lu'):6.0f} {m('ld'):6.0f}")
    print(f"{'all':>14s} {len(rows):4d} {statistics.mean(x['up'] for x in rows) * 100:7.0f}% "
          f"{statistics.mean(x['mean'] for x in rows) * 100:7.2f}% {statistics.mean(x['sd'] for x in rows) * 100:6.2f}% "
          f"{statistics.mean(x['lu'] for x in rows):6.0f} {statistics.mean(x['ld'] for x in rows):6.0f}")
    for k in ("lu", "ld", "main_gt5", "main_gt7", "sd"):
        print(f"{k}: {statistics.mean(x[k] for x in rows):.6f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=10)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--real", action="store_true")
    ap.add_argument("--since", default="", help="first historical trading day, YYYY-MM-DD")
    ap.add_argument("--pages-ref", help="read real K-lines from a local gh-pages commit (full SHA)")
    ap.add_argument("--table", nargs="*", help="JSON-lines files of simulated days to tabulate")
    args = ap.parse_args()
    if args.real:
        table([x for x in real_days(args.pages_ref) if x["date"] >= args.since], "历史日 K")
        return
    if args.table:
        rows = [json.loads(ln) for f in args.table for ln in Path(f).read_text(encoding="utf-8-sig").splitlines() if ln.strip()]
        table(rows, f"模拟（{len(rows)} 天）")
        return
    for d in sim_days(args.days, args.seed):
        print(json.dumps(d, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
