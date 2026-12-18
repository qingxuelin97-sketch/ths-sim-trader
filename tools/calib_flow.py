"""Per-stock trade activity against the real tape, on the 3-second Level-1 snapshot grid.

For each stock with a cached Tencent tick sample (data/market_cache/vol_profile_*.json) the full
order-book simulation runs for the morning session and is compared with the sample:
  * share of 3-second snapshots with at least one trade (real: prints per minute / 20),
  * median volume of an active snapshot (lots),
  * which participant class sent the aggressive orders,
  * turnover against the 20-day average, five-level depth and spread (sampled every minute).

Run:  python tools/calib_flow.py [--seed 24] [--minutes 120] [--browser]
--browser builds each stock's retail crowd as the web version does (1,200 accounts standing for the
full population) to check that it trades like the local one.
"""
from __future__ import annotations

import argparse
import glob
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from simcore import rules as R  # noqa: E402
from simcore.engine import SimEngine  # noqa: E402
from simcore.market import StockMarket  # noqa: E402


def load_real() -> dict[str, dict]:
    out = {}
    for f in glob.glob(str(ROOT / "data" / "market_cache" / "vol_profile_*.json")):
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        out[d["symbol"]] = d
    return out


def run(seed: int, minutes: int, browser: bool) -> list[dict]:
    real = load_real()
    log: dict[str, list] = {}
    orig_rec = StockMarket._record_trade

    def rec(self, f):
        if self.phase == "CONTINUOUS":
            agg = f.buy.cls if f.aggressor == 1 else (f.sell.cls if f.aggressor == -1 else "A")
            log.setdefault(self.sym, []).append((self.t, f.qty, agg))
        return orig_rec(self, f)

    StockMarket._record_trade = rec
    if browser:
        import simcore.browser as _b
        orig_build = SimEngine._build_agents

        def build(self, m):
            old = _b.in_browser
            _b.in_browser = lambda: True
            try:
                return orig_build(self, m)
            finally:
                _b.in_browser = old
        SimEngine._build_agents = build
    syms = sorted(real)
    e = SimEngine(seed=seed, state_file=None, load_state=False, whole_market=True, symbols=syms)
    e.game_events = False
    for s in syms:
        e.ensure_l1(s)
    e.jump_to_open(0)
    end = R.T_0930 + minutes * 60
    depth = {s: [] for s in syms}
    spread = {s: [] for s in syms}
    while e.t < end:
        e.run_until(min(end, e.t + 60))
        for s in syms:
            m = e.markets.get(s)
            b, a = (m.book.best_bid(), m.book.best_ask()) if m else (None, None)
            if b and a:
                px = (a + b) / 200.0 * m.fx_rate
                depth[s].append((m.book.depth_qty(1, 5) + m.book.depth_qty(-1, 5)) / 2 * px)
                spread[s].append((a - b) / ((a + b) / 2) * 1e4)
    rows = []
    n_win = minutes * 60 // 3
    for s in syms:
        m = e.markets.get(s)
        d = real[s]
        fills = [x for x in log.get(s, []) if R.T_0930 <= x[0] < end]
        wins: dict[int, int] = {}
        for t, q, _ in fills:
            k = int((t - R.T_0930) // 3)
            wins[k] = wins.get(k, 0) + q
        agg: dict[str, int] = {}
        for _, _, c in fills:
            agg[c] = agg.get(c, 0) + 1
        rows.append({
            "sym": s, "name": d["name"], "f3": len(wins) / n_win,
            "f_real": min(1.0, d["real_trades_per_min"] * 3 / 60),
            "lots": statistics.median(wins.values()) / 100 if wins else 0.0, "lots_real": d.get("tick_lots_median"),
            "fills_per_min": len(fills) / minutes,
            "aggressor": {k: round(v / max(1, len(fills)), 3) for k, v in agg.items()},
            "turnover_vs_adv": (m.amount * m.fx_rate) / (d["adv_20d_rmb"] * minutes / 240.0) if m else 0.0,
            "depth5_wan": statistics.median(depth[s]) / 1e4 if depth[s] else 0.0,
            "spread_bps": statistics.median(spread[s]) if spread[s] else 0.0, "spread_real": d.get("real_spread_bps"),
        })
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=24)
    ap.add_argument("--minutes", type=int, default=120, choices=range(10, 121), metavar="10..120")
    ap.add_argument("--browser", action="store_true")
    ap.add_argument("--json", help="also write the rows to this file")
    o = ap.parse_args()
    t0 = time.time()
    rows = run(o.seed, o.minutes, o.browser)
    print(f"{len(rows)} stocks, {o.minutes} min, {'browser' if o.browser else 'local'} crowd, {time.time() - t0:.0f}s")
    print(f"{'symbol':9} {'active 3s sim/real':>18} {'lots sim/real':>14} {'fills/min':>9} {'retail%':>7} {'turnover/ADV':>12} {'spread sim/real':>15}")
    for r in rows:
        print(f"{r['sym']:9} {r['f3']:8.2f} / {r['f_real']:<7.2f} {r['lots']:6.1f} / {r['lots_real'] or 0:<6} {r['fills_per_min']:9.1f} "
              f"{100 * r['aggressor'].get('R', 0):7.0f} {r['turnover_vs_adv']:12.2f} {r['spread_bps']:7.1f} / {r['spread_real'] or 0:<6.1f}")
    ratio = [r["f3"] / max(0.01, r["f_real"]) for r in rows]
    print(f"median active-snapshot ratio sim/real {statistics.median(ratio):.2f}; "
          f"below 0.8x: {sum(1 for x in ratio if x < 0.8)} of {len(ratio)}")
    if o.json:
        Path(o.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
