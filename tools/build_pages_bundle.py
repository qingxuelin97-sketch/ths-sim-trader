"""Pack pure-Python simcore modules and required data snapshots into sim-bundle.json for GitHub Pages (Pyodide)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from simcore.universe import INDICES, SEED  # noqa: E402

EXCLUDED_PY = {"server.py"}


def build_bundle(out_path: Path) -> None:
    files: dict[str, str] = {}

    # Pure-Python simcore modules (no FastAPI/uvicorn dependency)
    for py in sorted((ROOT / "simcore").glob("*.py")):
        if py.name in EXCLUDED_PY:
            continue
        files[f"simcore/{py.name}"] = py.read_text(encoding="utf-8")

    # Data snapshots required by universe / evidence / holders
    data_dir = ROOT / "data"
    targets = data_dir / "real_targets.json"
    if targets.exists():
        files["data/real_targets.json"] = targets.read_text(encoding="utf-8")

    stock_syms = [row[0] for row in SEED]
    index_syms = [row[0] for row in INDICES]

    for sym in stock_syms:
        for rel in (
            f"data/kline_cache/{sym}_1d.json",
            f"data/holders/{sym}.json",
            f"data/real_intraday/{sym}_5m.json",
        ):
            p = ROOT / rel
            if p.exists():
                files[rel] = p.read_text(encoding="utf-8")

    for sym in index_syms:
        rel = f"data/kline_cache/{sym}_1d.json"
        p = ROOT / rel
        if p.exists():
            files[rel] = p.read_text(encoding="utf-8")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"version": 1, "files": files}, ensure_ascii=False, separators=(",", ":"))
    out_path.write_text(payload, encoding="utf-8")
    print(f"Wrote {out_path} ({len(files)} files, {len(payload.encode('utf-8')) / 1024:.1f} KB)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "simcore" / "static" / "sim-bundle.json"))
    args = ap.parse_args()
    build_bundle(Path(args.out))


if __name__ == "__main__":
    main()
