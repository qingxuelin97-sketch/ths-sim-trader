"""Compute calibration targets from real market data → data/real_targets.json.

* Daily range targets per stock: last WINDOW trading days of forward-adjusted daily bars
  (data/kline_cache, real 同花顺/腾讯 daily K-lines cached by the legacy app).
* Intraday shape (pooled over the universe): data/real_intraday/<sym>_5m.json
  (新浪 5-minute bars, fetched by tools/fetch_real_data.py).

    python tools/real_targets.py
"""
from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from range_metrics import daily_metrics, intraday_metrics  # noqa: E402
from simcore import chips  # noqa: E402
from simcore.rules import classify  # noqa: E402
from simcore.universe import SEED, _load_history  # noqa: E402

WINDOW = 120
LIMIT = {"MAIN": 0.10, "ST": 0.05, "STAR": 0.20, "CHINEXT": 0.20, "BSE": 0.30}


def real_daily_days(sym: str, board: str, window: int = WINDOW) -> list[dict]:
    hist = chips.forward_adjust(_load_history(sym), board)
    days = []
    for a, b in zip(hist, hist[1:]):
        days.append({"pc": a["close"], "o": b["open"], "h": b["high"], "l": b["low"], "c": b["close"],
                     "v": b.get("volume", 0), "date": b["date"]})
    return days[-window:]


def real_intraday_days(sym: str) -> list[dict]:
    p = ROOT / "data" / "real_intraday" / f"{sym}_5m.json"
    if not p.exists():
        return []
    raw = json.loads(p.read_text(encoding="utf-8"))
    by_day: dict[str, list] = defaultdict(list)
    for t, o, h, l, c, v in raw["bars"]:
        by_day[t[:10]].append([o, h, l, c, v])
    out = []
    for d in sorted(by_day):
        s = by_day[d]
        if len(s) == 48:
            out.append({"date": d, "slots": s})
    return out


def main() -> None:
    per_stock = {}
    pooled = []
    for sym, name, *_ in SEED:
        _, board = classify(sym, name)
        dm = daily_metrics(real_daily_days(sym, board), LIMIT.get(board, 0.1))
        idays = real_intraday_days(sym)
        im = intraday_metrics(idays)
        pooled.extend(idays)
        per_stock[sym] = {"name": name, "board": board, "daily": dm,
                          "intraday": {k: im.get(k) for k in ("n_days", "first5_vol_pct", "first30_range_share",
                                                              "high_in_first30_pct", "low_in_first30_pct")}}
        print(f"{sym} {name:6s} n={dm['n']:3d} σ={dm['sigma']*100:5.2f}% range mean {dm['range_mean']*100:5.2f}% "
              f"med {dm['range_median']*100:5.2f}% p90 {dm['range_p90']*100:5.2f}% gap {dm['gap_abs_mean']*100:4.2f}% "
              f"body/rng {dm['body_over_range']:.2f} acf1 {dm['range_acf1']:.2f} r~v {dm['range_volume_corr']:.2f}")
    pm = intraday_metrics(pooled)
    out = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "window_days": WINDOW,
        "sources": {
            "daily": "data/kline_cache/<sym>_1d.json（真实日K，前复权处理除权）",
            "intraday": "data/real_intraday/<sym>_5m.json（新浪财经5分钟K线，约21个交易日）",
        },
        "per_stock": per_stock,
        "intraday_pooled": pm,
    }
    (ROOT / "data" / "real_targets.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("pooled intraday:", {k: v for k, v in pm.items() if not isinstance(v, list)})


if __name__ == "__main__":
    main()
