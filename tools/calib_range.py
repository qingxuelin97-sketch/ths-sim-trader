"""Run the simulator and compare daily range / intraday shape with real targets.

    python tools/calib_range.py --days 8 --workers 3            # all 12 stocks
    python tools/calib_range.py --days 20 --stocks sz000001,sh600519 --json out.json

Targets come from data/real_targets.json (tools/real_targets.py).  Acceptance bands
(plan §3): per-stock mean range within ±15% of real; pooled median / p90 of
range-in-units-of-real-mean within ±20%; |gap| within ±30%; body/range 0.40–0.55;
first-30-min share of range 0.55–0.75; highs/lows in the first 30 min 35–55%;
first-5-min volume share 9–16%.  Exit code 1 if any band fails.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics as st
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from range_metrics import daily_metrics, intraday_metrics, slots_from_minutes  # noqa: E402

LIMIT = {"MAIN": 0.10, "ST": 0.05, "STAR": 0.20, "CHINEXT": 0.20, "BSE": 0.30}


def run_stock(args: tuple[str, int, int]) -> dict:
    sym, days, seed = args
    from simcore import rules as R
    from simcore.engine import SimEngine
    t0 = time.time()
    eng = SimEngine(state_file=None, load_state=False, symbols=[sym], seed=seed)
    eng.game_events = False          # calibration measures the market, not game events
    m = eng.markets[sym]
    out = []
    shares = []
    for d in range(days):
        pc = m.prev_close / 100.0
        eng.run_until(R.DAY_END)
        b = m.history[-1]
        rec = {"pc": pc, "o": b["open"], "h": b["high"], "l": b["low"], "c": b["close"], "v": b["volume"],
               "slots": slots_from_minutes(m.bars)}
        out.append(rec)
        shares.append(m.participant_shares())
        if d < days - 1:
            eng.next_day()
    part = {c: round(st.mean(s[c] for s in shares) * 100, 1) for c in shares[0]} if shares else {}
    return {"symbol": sym, "days": out, "board": m.spec.board, "secs": round(time.time() - t0, 1),
            "participants": part, "adv": m.spec.adv_shares}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=8)
    ap.add_argument("--stocks", default="")
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--json", default="")
    ap.add_argument("--fit", action="store_true",
                    help="update data/sim_calibration.json: range_scale ← range_scale × (real/sim)^0.9")
    a = ap.parse_args()
    targets = json.loads((ROOT / "data" / "real_targets.json").read_text(encoding="utf-8"))
    syms = [s for s in a.stocks.split(",") if s] or list(targets["per_stock"])
    jobs = [(s, a.days, a.seed * 1000 + i) for i, s in enumerate(syms)]
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        res = list(ex.map(run_stock, jobs))
    fails = []
    print(f"{'stock':10s} {'real':>6s} {'sim':>6s} {'ratio':>6s} | {'gapR':>5s} {'gapS':>5s} | {'bodyS':>5s} | "
          f"{'vol/ADV':>7s} | participants R/Q/I/H/U   secs")
    pooled_norm = []
    pooled_days = []
    real_norm = []
    for r in res:
        tg = targets["per_stock"][r["symbol"]]["daily"]
        sm = daily_metrics(r["days"], LIMIT.get(r["board"], 0.1))
        ratio = sm["range_mean"] / tg["range_mean"]
        pooled_norm += [(d["h"] - d["l"]) / d["pc"] / tg["range_mean"] for d in r["days"]]
        real_norm += [tg["range_median"] / tg["range_mean"], tg["range_p90"] / tg["range_mean"]]
        pooled_days += r["days"]
        vadv = st.mean(d["v"] for d in r["days"]) / r["adv"]
        p = r["participants"]
        print(f"{r['symbol']:10s} {tg['range_mean']*100:6.2f} {sm['range_mean']*100:6.2f} {ratio:6.2f} | "
              f"{tg['gap_abs_mean']*100:5.2f} {sm['gap_abs_mean']*100:5.2f} | {sm['body_over_range']:5.2f} | "
              f"{vadv:7.2f} | {p.get('R',0):4.0f} {p.get('Q',0):4.0f} {p.get('I',0):4.0f} {p.get('H',0):4.0f} "
              f"{p.get('U',0):3.0f}   {r['secs']}")
        if not 0.85 <= ratio <= 1.15:
            fails.append(f"{r['symbol']} range mean ratio {ratio:.2f}")
        g = sm["gap_abs_mean"] / max(1e-9, tg["gap_abs_mean"])
        if not 0.7 <= g <= 1.3:
            fails.append(f"{r['symbol']} gap ratio {g:.2f}")
    # pooled distribution of range in units of each stock's real mean
    real_med = st.mean(real_norm[0::2])
    real_p90 = st.mean(real_norm[1::2])
    ys = sorted(pooled_norm)
    med = st.median(ys)
    p90 = ys[min(len(ys) - 1, int(round(0.9 * (len(ys) - 1))))]
    im = intraday_metrics(pooled_days)
    body = st.mean(abs(d["c"] - d["o"]) / (d["h"] - d["l"]) for d in pooled_days if d["h"] > d["l"])
    rt = targets["intraday_pooled"]
    print(f"\npooled range/real-mean: median {med:.2f} (real {real_med:.2f})  p90 {p90:.2f} (real {real_p90:.2f})"
          f"  body/range {body:.2f} (real 0.47)")
    for k, lo, hi in (("first5_vol_pct", 9, 16), ("first30_range_share", 0.55, 0.75),
                      ("high_in_first30_pct", 35, 55), ("low_in_first30_pct", 35, 55),
                      ("high_in_last30_pct", None, None), ("low_in_last30_pct", None, None),
                      ("last10_vol_pct", None, None)):
        v = im.get(k)
        ok = lo is None or (v is not None and lo <= v <= hi)
        print(f"  {k:22s} sim {v!s:>7s}  real {rt.get(k)!s:>7s}  {'ok' if ok else 'FAIL'}")
        if not ok:
            fails.append(f"{k} {v}")
    if not 0.8 <= med / real_med <= 1.2:
        fails.append(f"pooled median {med:.2f} vs {real_med:.2f}")
    if not 0.8 <= p90 / real_p90 <= 1.2:
        fails.append(f"pooled p90 {p90:.2f} vs {real_p90:.2f}")
    if not 0.40 <= body <= 0.55:
        fails.append(f"body/range {body:.2f}")
    if a.json:
        Path(a.json).write_text(json.dumps({"results": res, "fails": fails}, ensure_ascii=False), encoding="utf-8")
    if a.fit:
        from simcore.universe import build_universe
        cur = {s.symbol: s.range_scale for s in build_universe()}
        p = ROOT / "data" / "sim_calibration.json"
        old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        scales = dict(old.get("range_scale", {}))
        for r in res:
            tg = targets["per_stock"][r["symbol"]]["daily"]
            sm = daily_metrics(r["days"], LIMIT.get(r["board"], 0.1))
            k = max(0.6, min(1.6, tg["range_mean"] / sm["range_mean"])) ** 0.9
            scales[r["symbol"]] = round(cur.get(r["symbol"], 1.0) * k, 3)
        p.write_text(json.dumps({
            "note": "Per-stock intraday latent-volatility scale so that simulated mean daily range matches the "
                    "real 120-day mean (data/real_targets.json). Fitted by tools/calib_range.py --fit.",
            "fitted_at": time.strftime("%Y-%m-%d %H:%M:%S"), "days_per_stock": a.days, "seed": a.seed,
            "range_scale": scales}, ensure_ascii=False, indent=1), encoding="utf-8")
        print("wrote", p, scales)
    print("\nFAILS:" if fails else "\nALL BANDS PASS", *fails, sep="\n  ")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
