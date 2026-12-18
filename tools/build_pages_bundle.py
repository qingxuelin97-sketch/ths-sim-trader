"""Build the static (GitHub Pages) runtime data next to the built frontend.

1. sim-bundle.json — the pure-Python simcore sources plus the data the engine reads at start:
   curated stocks' daily K / F10 holders / 5-minute profiles, data/real_targets.json, the
   whole-market snapshot data/universe/universe.json and data/universe/indices.json.
2. data/klines/shard_XX.json — real daily K of every A share (from data/universe/klines),
   split into 64 shards (simcore.browser.shard_of); the browser reads a shard when a stock is
   promoted to full simulation.
3. data/f10/shard_XX.json — F10 股东资料 of every A share (top-10 float holders, holder count;
   from data/universe/f10, tools/fetch_f10_bulk.py); read by simcore.browser.remote_f10.

Usage:  python tools/build_pages_bundle.py [--out simcore/static/sim-bundle.json] [--klines DIR] [--days 160]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from simcore.browser import N_SHARDS, shard_of  # noqa: E402
from simcore.universe import INDICES, SEED  # noqa: E402

EXCLUDED_PY = {"server.py"}


def build_bundle(out_path: Path) -> None:
    files: dict[str, str] = {}
    for py in sorted((ROOT / "simcore").glob("*.py")):
        if py.name in EXCLUDED_PY:
            continue
        files[f"simcore/{py.name}"] = py.read_text(encoding="utf-8")
    data_dir = ROOT / "data"
    for p in sorted((data_dir / "market_cache").glob("vol_profile_*.json")):
        files[f"data/market_cache/{p.name}"] = p.read_text(encoding="utf-8")
    for rel in ("data/real_targets.json", "data/sim_calibration.json",
                "data/universe/universe.json", "data/universe/indices.json"):
        p = ROOT / rel
        if p.exists():
            files[rel] = p.read_text(encoding="utf-8")
    for row in SEED:
        sym = row[0]
        for rel in (f"data/kline_cache/{sym}_1d.json", f"data/holders/{sym}.json",
                    f"data/real_intraday/{sym}_5m.json"):
            p = ROOT / rel
            if p.exists():
                files[rel] = p.read_text(encoding="utf-8")
    for sym, _name, _beta in INDICES:
        p = data_dir / "kline_cache" / f"{sym}_1d.json"
        if p.exists():
            files[f"data/kline_cache/{sym}_1d.json"] = p.read_text(encoding="utf-8")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"version": 2, "files": files}, ensure_ascii=False, separators=(",", ":"))
    out_path.write_text(payload, encoding="utf-8")
    print(f"Wrote {out_path} ({len(files)} files, {len(payload.encode('utf-8')) / 1024:.0f} KB)")


def build_kline_shards(out_dir: Path, days: int) -> None:
    src = ROOT / "data" / "universe" / "klines"
    snap = json.loads((src.parent / "universe.json").read_text(encoding="utf-8"))
    asof = snap.get("trade_date")
    symbols = {row[snap["fields"].index("symbol")] for row in snap["rows"]}
    shards: list[dict] = [{} for _ in range(N_SHARDS)]
    n = 0
    for p in sorted(src.glob("*.json")):
        if p.stem not in symbols:
            continue
        try:
            rows = json.loads(p.read_text(encoding="utf-8"))
            bars = [b for b in rows if not asof or b["time"] <= asof][-days:]
            if not bars:
                continue
        except Exception:
            continue
        # compact rows: [date, open, high, low, close, volume_lots] (simcore.browser expands them)
        shards[shard_of(p.stem)][p.stem] = [[b["time"], b["open"], b["high"], b["low"], b["close"],
                                             b["volume_lots"]] for b in bars]
        n += 1
    out_dir.mkdir(parents=True, exist_ok=True)
    total = 0
    for k, sh in enumerate(shards):
        f = out_dir / f"shard_{k:02d}.json"
        f.write_text(json.dumps(sh, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        total += f.stat().st_size
    print(f"Wrote {N_SHARDS} kline shards for {n} stocks to {out_dir} ({total / 1e6:.1f} MB)")


def copy_f10_shards(out_dir: Path) -> None:
    src = ROOT / "data" / "universe" / "f10"
    out_dir.mkdir(parents=True, exist_ok=True)
    n, total = 0, 0
    for k in range(N_SHARDS):
        p = src / f"shard_{k:02d}.json"
        try:
            sh = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            sh = {}
        n += len(sh)
        f = out_dir / f"shard_{k:02d}.json"
        f.write_text(json.dumps(sh, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        total += f.stat().st_size
    print(f"Wrote {N_SHARDS} F10 shards for {n} stocks to {out_dir} ({total / 1e6:.1f} MB)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "simcore" / "static" / "sim-bundle.json"))
    ap.add_argument("--klines", default=str(ROOT / "simcore" / "static" / "data" / "klines"))
    ap.add_argument("--f10", default=None, help="output dir of the F10 shards (default: <klines>/../f10)")
    ap.add_argument("--days", type=int, default=160, help="daily bars per stock in the shards")
    args = ap.parse_args()
    build_bundle(Path(args.out))
    build_kline_shards(Path(args.klines), args.days)
    copy_f10_shards(Path(args.f10) if args.f10 else Path(args.klines).parent / "f10")


if __name__ == "__main__":
    main()
