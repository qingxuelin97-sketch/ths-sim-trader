"""Running the same engine in the browser (Pyodide on GitHub Pages).

* Full order-book simulation is limited to a few stocks at a time (the rest of the market runs in
  the whole-market layer, which is numpy and cheap); any stock is promoted when it is opened.
* Real daily K for the whole market is published by tools/build_pages_bundle.py as sharded static
  files (data/klines/shard_XX.json) next to the page and read on demand when a stock is promoted.
"""
from __future__ import annotations

import json
import sys
import zlib
from typing import Optional

N_SHARDS = 64
# curated stocks that start in full simulation in the browser (others are promoted on demand)
BROWSER_SEED = ["sh600519", "sz000001", "sz300750", "sh688981", "sz300059", "sz000721", "usNVDA"]
BROWSER_L1_EXTRA = 6

_shards: dict[int, dict] = {}
_base: Optional[str] = None


def in_browser() -> bool:
    return sys.platform == "emscripten"


def shard_of(sym: str) -> int:
    """Stable shard index shared by the bundle builder and the browser."""
    return zlib.crc32(sym.encode("ascii")) % N_SHARDS


def _base_url() -> str:
    global _base
    if _base is None:
        try:
            import js  # type: ignore  # Pyodide: the worker's own location
            href = str(js.location.href)
            _base = href[: href.rfind("/") + 1]
        except Exception:
            _base = "./"
    return _base


def remote_klines(sym: str) -> list[dict]:
    """Real daily bars for `sym` from the published shards (synchronous XHR, allowed in a worker)."""
    k = shard_of(sym)
    sh = _shards.get(k)
    if sh is None:
        try:
            from pyodide.http import open_url  # type: ignore
            sh = json.loads(open_url(f"{_base_url()}data/klines/shard_{k:02d}.json").read())
        except Exception:
            sh = {}
        _shards[k] = sh
    rows = sh.get(sym, [])
    return [{"time": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4], "volume_lots": r[5],
             "turnover": r[5] * 100 * (r[1] + r[4]) / 2.0} for r in rows]


_f10: dict[int, dict] = {}


def remote_f10(sym: str) -> dict:
    """F10 股东资料 (top-10 float holders, holder count) from the published shards."""
    k = shard_of(sym)
    sh = _f10.get(k)
    if sh is None:
        try:
            from pyodide.http import open_url  # type: ignore
            sh = json.loads(open_url(f"{_base_url()}data/f10/shard_{k:02d}.json").read())
        except Exception:
            sh = {}
        _f10[k] = sh
    return dict(sh.get(sym) or {})

