"""Offline diagnostic: who sells to you when you push a stock up?

The user buys aggressively for a while (a few % of ADV); the script reports the price
path and the sellers by group and motive — retail take-profit / break-even (回本) /
T sells, other holders (产业资本/PE/大户), quants, institutions, hot money — plus any
减持 announcements in the following days.  This is a god-view tool for checking the
model; the trading UI never shows this.

    python tools/scenario_pump.py --symbol sz000721 --adv 0.15 --minutes 45 --days 3
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from simcore import rules as R  # noqa: E402
from simcore.engine import SimEngine  # noqa: E402
from simcore.market import CLASS_CN, StockMarket  # noqa: E402

TAG_CN = {"take": "止盈", "breakeven": "回本卖出", "T": "做T高抛", "stop": "止损", "base": "随手卖/调仓",
          "herd": "跟风", "short_exit": "超短隔日卖", "magnet": "涨跌停磁吸", "hold": "股东减持/逢高出",
          "lp": "做市挂单", "qa": "量化短线", "qr": "量化回归", "child": "机构母单", "value": "机构价值单",
          "exit": "游资出货", "dip": "低吸", "forced": "强平", "moc": "收盘回转", "auc": "竞价挂单"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="sz000721")
    ap.add_argument("--adv", type=float, default=0.15, help="total buy size as a fraction of ADV")
    ap.add_argument("--minutes", type=float, default=45.0)
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--seed", type=int, default=11)
    a = ap.parse_args()
    sellers: dict[tuple[str, str], int] = defaultdict(int)
    hooked = {"on": False}
    orig = StockMarket._on_fills

    def hook(self, fills, aggressor=None, *args, **kw):
        if hooked["on"]:
            for f in fills:
                if f.buy.cls == "U":
                    sellers[(f.sell.cls, f.sell.tag)] += f.qty
        return orig(self, fills, aggressor, *args, **kw)

    StockMarket._on_fills = hook
    eng = SimEngine(state_file=None, load_state=False, symbols=[a.symbol], seed=a.seed, user_cash=5e8)
    m = eng.markets[a.symbol]
    eng.run_until(R.T_0930 + 600)
    start_px = m.last_or_prev()
    target = int(m.V * a.adv)
    t_end = m.t + a.minutes * 60
    hooked["on"] = True
    bought = 0
    while m.t < t_end and bought < target:
        ask = m.book.best_ask()
        if ask is not None:
            q = max(100, int(min(target - bought, m.V / 400) // 100 * 100))
            r = eng.place_order(a.symbol, "BUY", "LIMIT", min(m.up, ask + 2) / 100.0, q)
            if r.get("ok"):
                bought += q
        eng.run_until(m.t + 20)
    hooked["on"] = False
    peak = m.high
    eng.run_until(R.DAY_END)
    print(f"{m.spec.name} {a.symbol}: bought {bought / 1e4:.0f}万股 ({bought / m.V:.0%} ADV) in {a.minutes:.0f} min; "
          f"price {start_px / 100:.2f} → peak {peak / 100:.2f} ({peak / start_px - 1:+.1%}) → close {m.last_or_prev() / 100:.2f}"
          f" ({m.last_or_prev() / start_px - 1:+.1%})")
    tot = sum(sellers.values()) or 1
    print("who sold to you:")
    for (cls, tag), q in sorted(sellers.items(), key=lambda x: -x[1])[:14]:
        print(f"   {CLASS_CN.get(cls, cls):8s} {TAG_CN.get(tag, tag):10s} {q / tot:6.1%}")
    for d in range(a.days):
        eng.next_day()
        eng.run_until(R.DAY_END)
        b = m.history[-1]
        anns = [x for x in m.announcements if x.get("date") == m.date and x.get("kind", "").startswith("减持")]
        print(f"day+{d + 1}: open {b['open']:.2f} close {b['close']:.2f} range {(b['high'] - b['low']) / b['open']:.1%}"
              f" vol/ADV {b['volume'] / m.V:.2f}" + (f"  公告: {anns[-1]['detail'][:40]}…" if anns else ""))


if __name__ == "__main__":
    main()
