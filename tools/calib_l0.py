"""Calibrate / check the whole-market layer (simcore.market_l0) against real daily K.

Real targets come from every stock's own last 120 trading days (data/universe/klines):
by board — share of days above / below ±3/5/7%, limit-up / limit-down closes, touching the
limit intraday, next-day limit continuation (连板), the mean daily range per stock, and the
total market turnover.  The simulated market runs L0 alone (no full order books) for --days.

Usage:  python tools/calib_l0.py [--days 15] [--seed 3]
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from simcore import evidence as ev  # noqa: E402
from simcore import rules as R  # noqa: E402
from simcore.market_l0 import WholeMarket, load_universe  # noqa: E402

LIM = {"MAIN": 0.10, "ST": 0.10, "STAR": 0.20, "CHINEXT": 0.20, "BSE": 0.30}
TH = (0.03, 0.05, 0.07)


def real_targets(wm: WholeMarket, window: int = 120) -> dict:
    out: dict = {}
    rng_ratio = []
    amt_by_day: dict[str, float] = {}
    for i, sym in enumerate(wm.syms):
        p = ROOT / "data" / "universe" / "klines" / f"{sym}.json"
        try:
            bars = json.loads(p.read_text(encoding="utf-8"))[-(window + 1):]
        except Exception:
            continue
        b_ = wm.board[i]
        lim = LIM[b_]
        d = out.setdefault(b_, {"n": 0, "up": [0, 0, 0], "dn": [0, 0, 0], "lu": 0, "ld": 0, "touch": 0,
                                "cont": [0, 0], "contd": [0, 0]})
        plu = pld = False
        for a, b in zip(bars, bars[1:]):
            pc = a["close"]
            if pc <= 0:
                continue
            r = b["close"] / pc - 1
            up = round(pc * (1 + lim) + 1e-9, 2)
            dn = round(pc * (1 - lim) + 1e-9, 2)
            d["n"] += 1
            for k, t in enumerate(TH):
                d["up"][k] += r > t
                d["dn"][k] += r < -t
            lu = b["close"] >= up - 0.005
            ld = b["close"] <= dn + 0.005
            d["lu"] += lu
            d["ld"] += ld
            d["touch"] += b["high"] >= up - 0.005
            if plu:
                d["cont"][0] += 1
                d["cont"][1] += lu
            if pld:
                d["contd"][0] += 1
                d["contd"][1] += ld
            plu, pld = lu, ld
            amt_by_day[b["time"]] = amt_by_day.get(b["time"], 0.0) + b["volume_lots"] * 100 * (b["open"] + b["close"]) / 2
    days = sorted(amt_by_day)[-20:]
    out["_turnover"] = statistics.mean(amt_by_day[d] for d in days) if days else 0.0
    return out


def simulate(wm: WholeMarket, days: int, seed: int, sigma_m: float) -> dict:
    rng = np.random.default_rng(seed)
    stats: dict = {}
    rng_sim = np.zeros(wm.N)
    turnover = []
    n_ind = len(wm.industries)
    for day in range(days):
        z = rng.standard_normal()
        overnight = rng.normal(0.0, ev.OVERNIGHT_SD_FRAC * sigma_m)
        wm.start_day(day, f"D{day}", overnight, z)
        pc = wm.pc.copy()
        up, dn = wm.up.copy(), wm.dn.copy()
        t = 0.0
        step = 3.0
        while t < R.DAY_END - 1e-9:
            t_new = min(R.DAY_END, t + step)
            k = R.slot5(t)
            if k is not None and t >= R.T_0930:
                var = sigma_m ** 2 * (1 - ev.OVERNIGHT_SD_FRAC ** 2) * ev.INTRADAY_VAR_W[k] / 300.0 * (t_new - t)
                dM = rng.normal(0.0, math.sqrt(var))
                dI = rng.standard_normal(n_ind) * np.sqrt(wm.ind_sigma ** 2 * ev.INTRADAY_VAR_W[k] / 300.0 * (t_new - t))
            else:
                dM, dI = 0.0, np.zeros(n_ind)
            wm.step(t, t_new, dM, dI)
            t = t_new
        r = wm.last / pc - 1.0
        lu = wm.last >= up - 1e-9
        ld = wm.last <= dn + 1e-9
        touch = wm.high >= up - 1e-9
        prev_lu, prev_ld = wm.lu_prev.copy(), wm.ld_prev.copy()
        rng_sim += (wm.high - wm.low) / pc
        turnover.append(float(wm.amt.sum()))
        for b_ in LIM:
            m = np.array([b == b_ for b in wm.board])
            d = stats.setdefault(b_, {"n": 0, "up": [0, 0, 0], "dn": [0, 0, 0], "lu": 0, "ld": 0, "touch": 0,
                                      "cont": [0, 0], "contd": [0, 0]})
            d["n"] += int(m.sum())
            for k_, th in enumerate(TH):
                d["up"][k_] += int((m & (r > th)).sum())
                d["dn"][k_] += int((m & (r < -th)).sum())
            d["lu"] += int((m & lu & ~wm.no_limit).sum())
            d["ld"] += int((m & ld & ~wm.no_limit).sum())
            d["touch"] += int((m & touch & ~wm.no_limit).sum())
            if day > 0:
                d["cont"][0] += int((m & prev_lu).sum())
                d["cont"][1] += int((m & prev_lu & lu).sum())
                d["contd"][0] += int((m & prev_ld).sum())
                d["contd"][1] += int((m & prev_ld & ld).sum())
        wm.end_day()
    stats["_turnover"] = statistics.mean(turnover)
    stats["_range_ratio"] = rng_sim / days / np.maximum(1e-4, wm.range_real)
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=15)
    ap.add_argument("--seed", type=int, default=3)
    args = ap.parse_args()
    snap = load_universe()
    if not snap:
        sys.exit("data/universe/universe.json missing — run tools/fetch_universe.py first")
    wm = WholeMarket(snap, args.seed)
    t0 = time.time()
    real = real_targets(wm)
    wm2 = WholeMarket(snap, args.seed)
    sim = simulate(wm2, args.days, args.seed, float(snap.get("market_sigma") or 0.009))
    print(f"{args.days} simulated days in {time.time() - t0:.0f}s\n")
    print(f"{'board':8s} {'':4s} {'>3%':>6s} {'>5%':>6s} {'>7%':>6s} {'<-3%':>6s} {'<-5%':>6s} {'<-7%':>6s}"
          f" {'LU%':>6s} {'touch':>6s} {'LD%':>6s} {'连板':>6s} {'连跌停':>6s}")
    for b_ in LIM:
        for tag, d in (("real", real.get(b_)), ("sim", sim.get(b_))):
            if not d or not d["n"]:
                continue
            n = d["n"]
            f = lambda x: f"{x / n * 100:6.2f}"
            print(f"{b_:8s} {tag:4s} {f(d['up'][0])} {f(d['up'][1])} {f(d['up'][2])} {f(d['dn'][0])} {f(d['dn'][1])}"
                  f" {f(d['dn'][2])} {f(d['lu'])} {f(d['touch'])} {f(d['ld'])}"
                  f" {d['cont'][1] / max(1, d['cont'][0]):6.3f} {d['contd'][1] / max(1, d['contd'][0]):6.3f}")
    print("\nsymmetric (|r|) — robust to the random market path of a short run:")
    for b_ in LIM:
        rd, sd = real.get(b_), sim.get(b_)
        if not rd or not sd or not sd["n"]:
            continue
        cells = []
        for k, t in enumerate(TH):
            a = (rd["up"][k] + rd["dn"][k]) / rd["n"] * 100
            b = (sd["up"][k] + sd["dn"][k]) / sd["n"] * 100
            cells.append(f"|r|>{int(t * 100)}% {b:5.2f}/{a:5.2f}")
        a = (rd["lu"] + rd["ld"]) / rd["n"] * 100
        b = (sd["lu"] + sd["ld"]) / sd["n"] * 100
        cells.append(f"limit {b:4.2f}/{a:4.2f}")
        print(f"  {b_:8s} sim/real  " + "  ".join(cells))
    rr = sim["_range_ratio"]
    print(f"\nrange sim/real per stock: median {np.median(rr):.2f}  p10 {np.percentile(rr, 10):.2f}  p90 {np.percentile(rr, 90):.2f}")
    print(f"total turnover: sim {sim['_turnover'] / 1e8:,.0f} 亿/day   real (last 20 days) {real['_turnover'] / 1e8:,.0f} 亿/day")
    lu_sim = sum(sim[b]["lu"] for b in LIM) / args.days
    ld_sim = sum(sim[b]["ld"] for b in LIM) / args.days
    print(f"limit-up closes per day: sim {lu_sim:.0f}  real {snap.get('limit_up_per_day')}   "
          f"limit-down: sim {ld_sim:.0f}  real {snap.get('limit_down_per_day')}")


if __name__ == "__main__":
    main()
