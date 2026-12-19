"""Intraday checkpoints for the local engine and Pyodide.

An order is shared by the price queue, broker, agent and exchange. Keep a
reference table for simulation objects and dictionaries rather than copying
them independently. The file contains data only. It cannot select imports,
constructors, callbacks, or paths. Numeric buffers retain their full precision.
"""
from __future__ import annotations

import base64
import itertools
import json
import random
import sys
import time
import zlib
from array import array
from collections import deque

from . import (accounts, agents, algos, book, career, chips, control, derivatives, funding, holders, live,
               mainforce, market, profiles, quant_sys, radar, regulation, retail, riskguard, roles, rules, universe)
from .statement import Statement
from .arena import Arena, Contestant
from .engine import SimEngine, WholeMarket, IndexBook, np

VERSION = 3
_TYPES = {cls.__name__: cls for cls in (
    SimEngine, Statement, Arena, Contestant, accounts.Account, accounts.Holding, agents.UserAgent, agents.Institution,
    career.CareerSystem, control.ControlBook, riskguard.RiskGuard,
    agents.QuantMM, agents.QuantAlpha, agents.HotMoney, algos.AlgoBook, book.LimitOrderBook,
    book.Order, chips.ChipDist, derivatives.DerivativesDesk, derivatives.FuturePos,
    derivatives.OptionPos, derivatives.ShortPos, funding.FundingPressureSystem,
    funding.LPCohort, funding.BridgeLoan, holders.InsiderHolder, holders.FreeHolder,
    live.LiveDesk, mainforce.MainForceManager, mainforce.MainForceAgent, market.StockMarket,
    profiles.Profile, profiles.EngineView, quant_sys.QuantStrategySystem, quant_sys.StockLock,
    quant_sys.QuantStrategy, radar._Memory, regulation.Regulator, regulation.AcctMon,
    regulation.RateMon, retail.RetailPopulation, roles.RoleManager, roles.MarketMakerDesk,
    rules.Fees, universe.StockSpec, WholeMarket, IndexBook,
) if cls is not None}
_SKIP = {
    SimEngine: {"state_file", "listeners", "_chips_cache", "_focus"},
    agents.UserAgent: {"_resolve", "on_event"},
    mainforce.MainForceAgent: {"log"},
}
_SCALARS = (str, int, float, bool, type(None))


def _buffer(raw: bytes) -> str:
    return base64.b64encode(zlib.compress(raw, 1)).decode("ascii")


def _unpack(text: str) -> bytes:
    return zlib.decompress(base64.b64decode(text, validate=True))


def dump(engine: SimEngine) -> str:
    records = []
    refs = {}

    def encode(v):
        cls = type(v)
        if cls in _SCALARS:
            return v
        if cls is list:
            # Long homogeneous vectors include price levels and retail account indices.
            if len(v) > 100 and all(type(x) in _SCALARS for x in v):
                return ["vector", v]
            return ["list", [encode(x) for x in v]]
        if cls is tuple:
            return ["tuple", [encode(x) for x in v]]
        if cls is deque:
            return ["deque", [encode(x) for x in v], v.maxlen]
        if cls is set:
            return ["set", [encode(x) for x in v]]
        if cls is array:
            return ["array", v.typecode, _buffer(v.tobytes()), v.itemsize]
        if cls is random.Random:
            return ["rng", v.getstate()]
        if np is not None:
            if cls is np.ndarray:
                return ["nd", v.dtype.str, v.shape, _buffer(v.tobytes())]
            if cls is np.random.Generator:
                return ["generator", v.bit_generator.state]
            if isinstance(v, np.generic):
                return v.item()
        if id(v) in refs:
            return ["ref", refs[id(v)]]
        idx = refs[id(v)] = len(records)
        records.append(None)
        if cls is dict:
            records[idx] = ["map", [[encode(k), encode(x)] for k, x in v.items()]]
        else:
            if _TYPES.get(cls.__name__) is not cls:
                raise TypeError(f"无法保存模拟类型 {cls.__name__}")
            keys = cls.__slots__ if hasattr(cls, "__slots__") else vars(v)
            skip = _SKIP.get(cls, ())
            fields = {k: encode(getattr(v, k)) for k in keys if k not in skip}
            records[idx] = [cls.__name__, fields]
        return ["ref", idx]

    encode(engine)
    now = time.monotonic()
    return json.dumps({"version": VERSION, "date": engine.date, "t": engine.t, "byteorder": sys.byteorder,
                       "focus_age": {k: now - t for k, t in engine._focus.items()}, "records": records},
                      separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def restore(engine: SimEngine, data: dict) -> None:
    if data["version"] != VERSION or data["byteorder"] != sys.byteorder:
        raise ValueError("存档格式不兼容")
    records = data["records"]
    if not records or records[0][0] != "SimEngine":
        raise ValueError("存档缺少模拟引擎")
    objects = [engine]
    for name, _ in records[1:]:
        objects.append({} if name == "map" else object.__new__(_TYPES[name]))

    def decode(v):
        if type(v) is not list:
            return v
        tag, x = v[:2]
        if tag == "ref":
            return objects[x]
        if tag == "vector":
            return x
        if tag == "list":
            return [decode(i) for i in x]
        if tag == "tuple":
            return tuple(map(decode, x))
        if tag == "deque":
            return deque(map(decode, x), maxlen=v[2])
        if tag == "set":
            return set(map(decode, x))
        if tag == "rng":
            rng = random.Random(0)
            rng.setstate((x[0], tuple(x[1]), x[2]))
            return rng
        if tag == "array":
            buf = array(x)
            if buf.itemsize != v[3]:
                raise ValueError("存档数值宽度不匹配")
            buf.frombytes(_unpack(v[2]))
            return buf
        if tag == "nd":
            dtype = np.dtype(x)
            if dtype.kind not in "biuf":
                raise ValueError("存档数组类型无效")
            return np.frombuffer(_unpack(v[3]), dtype=dtype).reshape(v[2]).copy()
        if tag == "generator":
            gen = np.random.default_rng(0)
            gen.bit_generator.state = x
            return gen
        raise ValueError(f"未知存档字段 {tag}")

    for obj, (name, fields) in zip(objects, records):
        if name == "map":
            obj.update((decode(k), decode(x)) for k, x in fields)
        else:
            skip = _SKIP.get(type(obj), ())
            for k, x in fields.items():
                if k.startswith("__") or k in skip:
                    raise ValueError("存档包含无效属性")
                object.__setattr__(obj, k, decode(x))
    engine.listeners = []
    now = time.monotonic()
    engine._focus = {k: now - age for k, age in data["focus_age"].items()}
    for m in itertools.chain(engine.markets.values(), engine._dormant.values()):
        for a in m.agents:
            if isinstance(a, agents.UserAgent):
                a._resolve, a.on_event = engine._account_of, engine._on_user_event
            if isinstance(a, mainforce.MainForceAgent):
                a.log = lambda msg, c=a.camp: engine.mainforce._log(c, msg)
