"""Read-only coverage report for a local universe or a fetched Pages commit.

python tools/audit_snapshot.py --pages-ref <40 character commit SHA>
python tools/audit_snapshot.py --root data/universe
"""
from __future__ import annotations

import argparse
from collections import Counter
import datetime
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from simcore.browser import N_SHARDS
from tools.fetch_universe import session_date


def audit(universe, indices, ends):
    col = universe["fields"].index("symbol")
    names = {r[col] for r in universe["rows"]}
    dates = {s: day for s, day in ends.items() if s in names and day}
    counts = Counter(dates.values())
    common = session_date({s: [{"time": day}] for s, day in dates.items()})
    declared = universe.get("trade_date", "")
    index_date = session_date(indices)
    return {
        "declared": declared, "index_date": index_date, "stock_date": common,
        "date_consistent": bool(common and declared == common and (not index_date or index_date == common)),
        "universe": len(names), "covered": len(dates), "on_stock_date": counts[common],
        "on_declared_date": counts[declared],
        "missing": sorted(names - dates.keys()), "outside_universe": sorted(ends.keys() - names),
        "ahead": sorted(s for s, day in dates.items() if day > common),
        "behind": sorted(s for s, day in dates.items() if day < common),
        "last_bar_counts": dict(sorted(counts.items())),
    }


def pages(ref):
    if not re.fullmatch(r"[0-9a-fA-F]{40}", ref):
        raise ValueError("请指定已抓取的完整 Pages 提交号")

    def read(path):
        raw = subprocess.check_output(["git", "show", f"{ref}:{path}"], cwd=ROOT)
        return json.loads(raw)

    files = read("sim-bundle.json")["files"]
    snap = json.loads(files["data/universe/universe.json"])
    indices = json.loads(files["data/universe/indices.json"])
    ends = {}
    for i in range(N_SHARDS):
        for sym, rows in read(f"data/klines/shard_{i:02d}.json").items():
            if sym in ends:
                raise ValueError(f"{sym} 出现在多个行情分片")
            if rows:
                ends[sym] = datetime.date.fromisoformat(rows[-1][0]).isoformat()
    return audit(snap, indices, ends)


def local(root):
    snap = json.loads((root / "universe.json").read_text(encoding="utf-8"))
    indices = json.loads((root / "indices.json").read_text(encoding="utf-8"))
    ends = {}
    for path in sorted((root / "klines").glob("*.json")):
        rows = json.loads(path.read_text(encoding="utf-8"))
        if rows:
            ends[path.stem] = datetime.date.fromisoformat(rows[-1]["time"]).isoformat()
    return audit(snap, indices, ends)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--pages-ref")
    group.add_argument("--root", type=Path, default=ROOT / "data/universe")
    parser.add_argument("--strict", action="store_true", help="fail on missing symbols or inconsistent dates")
    args = parser.parse_args()
    result = pages(args.pages_ref) if args.pages_ref else local(args.root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.strict and (not result["date_consistent"] or result["missing"] or result["ahead"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
