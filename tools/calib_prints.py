"""Compare displayed A-share prints with cached observations without changing matching.

Run with: python tools/calib_prints.py --minutes 15 --seed 24
"""
from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from simcore import evidence, rules as R
from simcore.engine import SimEngine
from simcore.universe import build_universe


def measure(minutes: int, seed: int) -> list[tuple[str, float, float, float]]:
    symbols = [s.symbol for s in build_universe() if s.symbol in evidence.PRINTS_PER_MIN]
    if not symbols:
        raise ValueError("No matching vol_profile samples under data/market_cache")
    e = SimEngine(seed=seed, state_file=None, whole_market=False, symbols=symbols)
    e.game_events = False            # calibration measures the market, not game events
    e.jump_to_open(0)
    start = {sym: m.n_trades for sym, m in e.markets.items()}
    e.run_until(R.T_0930 + minutes * 60)
    rows = []
    for sym, m in e.markets.items():
        published = sum(1 for p in m.prints if p[0] >= 0 and p[1] > R.T_0930)
        if sum(p[3] for p in m.prints) != m.volume or abs(sum(p[5] for p in m.prints) / 100 - m.amount) > 0.01:
            raise AssertionError(f"{sym}: published volume or turnover does not reconcile")
        rows.append((sym, m.print_rate, published / minutes, (m.n_trades - start[sym]) / minutes))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, default=15, choices=range(1, 121), metavar="1..120")
    parser.add_argument("--seed", type=int, default=24)
    opts = parser.parse_args()
    results = measure(opts.minutes, opts.seed)
    print("symbol    cached/min  published/min  fills/min")
    for sym, rate, prints, fills in results:
        print(f"{sym}  {rate:10.2f}  {prints:13.2f}  {fills:9.2f}")
    print(f"median ({len(results)})", *(round(statistics.median(col), 2) for col in list(zip(*results))[1:]))
