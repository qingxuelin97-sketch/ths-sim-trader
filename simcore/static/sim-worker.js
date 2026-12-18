/* Web Worker: runs the real pure-Python simcore engine inside Pyodide (WebAssembly) for static hosting (GitHub Pages). */

const PYODIDE_CDNS = [
  'https://cdn.jsdelivr.net/pyodide/v0.27.5/full/',
  'https://fastly.jsdelivr.net/pyodide/v0.27.5/full/',
  'https://gcore.jsdelivr.net/pyodide/v0.27.5/full/',
];

let pyodide = null;
let ready = false;
let subSymbol = '';
let tickTimer = null;
let lastPerf = 0;
let lastPush = 0;
let lastSave = 0;
let tickFn = null;
let makeFrameFn = null;
let handleRpcFn = null;
let exportStateFn = null;

function postBoot(stage, pct) {
  self.postMessage({ type: 'boot', stage, pct });
}

function loadPyodideScript() {
  let lastErr = null;
  for (const base of PYODIDE_CDNS) {
    try {
      importScripts(base + 'pyodide.js');
      return base;
    } catch (e) {
      lastErr = e;
    }
  }
  throw lastErr || new Error('无法加载 Pyodide 运行环境');
}

const BRIDGE_PY = `
import json
import math
import random
from pathlib import Path
from simcore import rules as R
from simcore import views as V
from simcore import chips as CH
from simcore import evidence as ev
from simcore import api as API
from simcore.engine import SimEngine
from simcore.retail import RetailPopulation
from simcore.agents import HotMoney, Institution, QuantAlpha, QuantMM, UserAgent, lot_of, round_lots
from simcore.holders import build_holders, classify

# Scale retail account count for crisp browser WASM boot (~1-2s) while preserving exact total cash/shares/order-size math.
_ORIG_BUILD_AGENTS = SimEngine._build_agents

def _web_build_agents(self, m):
    spec = m.spec
    rng = random.Random(self.rng.random())
    P = m.prev_close / 100.0
    P_cny = P * m.fx_rate
    A = spec.adv_shares * P_cny
    V_sh = spec.adv_shares
    g = max(1.0, A / 15e8)
    sR, sQ, sI, sH = ev.TURNOVER_SHARE_TARGET[spec.style]
    if not spec.hot:
        sR += sH * 0.75
        sH *= 0.25
    lot = lot_of(spec.board)
    m.agents = []
    n_orig = int(min(25000, max(2000, 5 * sR * A / (g * 0.72 * 82_000.0))))
    n_r = min(n_orig, 1200)
    bal_scale = n_orig / max(1, n_r)
    divs = (spec.holders or {}).get("dividends")
    dist = CH.build(spec.history, spec.float_shares, spec.board, dividends=divs) if spec.history else None
    m.chips0 = dist
    retail = RetailPopulation("R", m, random.Random(rng.random()), n_r, g, sR * A, dist)
    if bal_scale > 1.01:
        for i in range(n_r):
            retail.cash[i] *= bal_scale
            if retail.old[i] > 0:
                retail.old[i] = max(lot, round_lots(spec.board, retail.old[i] * bal_scale))
            if retail.debt[i] > 0:
                retail.debt[i] *= bal_scale
        retail._build_triggers(m)
    m.agents.append(retail)
    vpm = V_sh / 240.0
    n_trades = A / (g * 60_000.0)
    sig_trade_c = spec.sigma_d * m.prev_close / math.sqrt(max(100.0, n_trades))
    h0 = max(0.5, 0.9 * sig_trade_c)
    n_mm = {"large": 4, "mid": 3, "small": 2}[spec.style]
    for k in range(n_mm):
        base_inv = max(lot, round_lots(spec.board, 0.6 * sQ * V_sh / n_mm))
        tick_frac = 1.0 / max(1.0, sig_trade_c)
        touch = max(lot, round_lots(spec.board, vpm * (0.10 + 0.35 * min(1.0, tick_frac)) * 2.0 / n_mm))
        m.agents.append(QuantMM(f"Q{k + 1}.{spec.code}", m, random.Random(rng.random()), base_inv,
                                base_inv * P_cny * 3.0, touch, h0))
    for k in range(2):
        base_inv = max(lot, round_lots(spec.board, 0.1 * sQ * V_sh))
        m.agents.append(QuantAlpha(f"Q{8 + k}.{spec.code}", m, random.Random(rng.random()), base_inv, base_inv * P_cny * 1.5,
                                   max(lot, round_lots(spec.board, 0.06 * vpm)), 0.6))
    n_i = {"large": 12, "mid": 6, "small": 3}[spec.style]
    hold = max(lot, round_lots(spec.board, 20 * sI * V_sh / n_i))
    for k in range(n_i):
        m.agents.append(Institution(f"I{k + 1}.{spec.code}", m, random.Random(rng.random()), hold, hold * P_cny * 1.0))
    float_cap = spec.float_shares * P_cny
    n_h = 3 if spec.hot else 1
    m.hot_today = False
    m.hot_late_entry = False
    for k in range(n_h):
        cash = min(2e8, max(2e7, 0.005 * float_cap)) * rng.uniform(0.6, 1.4)
        m.agents.append(HotMoney(f"H{k + 1}.{spec.code}", m, random.Random(rng.random()), cash))
    m.agents.extend(build_holders(m, random.Random(rng.random()), dist))
    self._attach_user_agent(m)
    inst_pct = sum(c["pct"] for c in classify(spec) if c["kind"] == "inst")
    inst_scale = {"large": 1.0, "mid": 0.8, "small": 0.4}[spec.style] * (0.6 if inst_pct < 2.0 else 1.0)
    m.calib = {"g": g, "n_retail": n_r, "h0_c": h0, "shares_target": (sR, sQ, sI, sH),
               "n_inst": n_i, "n_hot": n_h, "inst_scale": inst_scale, "inst_top10_pct": round(inst_pct, 2)}

SimEngine._build_agents = _web_build_agents

_STATE_PATH = Path("/tmp/ths_sim_v2_state.json")
_eng = None

def init_engine(saved_json=None):
    global _eng
    if saved_json:
        try:
            _STATE_PATH.write_text(saved_json, encoding="utf-8")
            _eng = SimEngine(state_file=_STATE_PATH, load_state=True)
            _eng.jump_to_open(4.0)
            return True
        except Exception:
            pass
    _eng = SimEngine(state_file=_STATE_PATH, load_state=False)
    _eng.jump_to_open(4.0)
    return True

def export_state():
    if _eng is None:
        return None
    _eng.save()
    return _STATE_PATH.read_text(encoding="utf-8") if _STATE_PATH.exists() else None

def _sym(raw):
    s = R.normalize_symbol(raw)
    if s not in _eng.markets:
        # 全市场任意一只：首次访问时切到完整撮合模拟（与 HTTP 服务端 sym_or_404 一致）
        ens = getattr(_eng, "ensure_l1", None)
        if ens is None or ens(s) is None:
            raise ValueError("该股票不在模拟股票池中")
    return s

def tick(dt):
    _eng.tick_realtime(float(dt))

def make_frame(sym):
    s = None
    if sym:
        try:
            s = _sym(sym)
        except Exception:
            s = None
    if s is None:
        s = next(iter(_eng.markets))
    msg = {
        "type": "frame",
        "status": V.status(_eng),
        "quote": V.book_l2(_eng, s),
        "ticks": V.ticks(_eng, s, 40),
        "minute_tail": V.minute(_eng, s)["points"][-3:],
        "account": V.account(_eng),
        "events": list(_eng.user_events)[-10:],
    }
    # 全市场（数千只）时不再每帧推送整表，报价表走 market_table 分页
    if len(_eng.markets) <= 200:
        msg["list"] = V.stock_list(_eng)
    if hasattr(V, "breadth"):
        try:
            msg["breadth"] = V.breadth(_eng)
        except Exception:
            pass
    return json.dumps(msg, ensure_ascii=False)

_KLINE_SRC = None

def _kline_period_ok(p):
    # 旧引擎只支持 day/week/month；新引擎（分钟/季/年K）在源码里会出现这些周期字面量
    global _KLINE_SRC
    if p in ("day", "week", "month"):
        return True
    if p not in ("1m", "5m", "15m", "30m", "60m", "quarter", "year"):
        return False
    if _KLINE_SRC is None:
        import inspect
        src = ""
        for mod in ("simcore.views", "simcore.market"):
            try:
                import importlib
                src += inspect.getsource(importlib.import_module(mod))
            except Exception:
                pass
        _KLINE_SRC = src
    return f'"{p}"' in _KLINE_SRC or f"'{p}'" in _KLINE_SRC

def _view(name):
    fn = getattr(V, name, None)
    if fn is None:
        raise ValueError(f"未知接口: {name}")
    return fn

def _call_kw_or_pos(fn, keys, a):
    kw = {k: a.get(k) for k in keys if a.get(k) is not None}
    try:
        return fn(_eng, **kw)
    except TypeError:
        return fn(_eng, *[a.get(k) for k in keys])

def handle_rpc(method, args_json):
    global _eng
    a = json.loads(args_json) if args_json else {}
    try:
        if method == "status":
            res = V.status(_eng)
        elif method == "stocks":
            res = V.stock_list(_eng)
        elif method == "quote":
            res = V.quote(_eng, _sym(a["s"]), 5)
        elif method == "book":
            res = V.book_l2(_eng, _sym(a["s"]))
        elif method == "ticks":
            res = V.ticks(_eng, _sym(a["s"]), max(1, min(1000, int(a.get("n", 120)))))
        elif method == "minute":
            res = V.minute(_eng, _sym(a["s"]))
        elif method == "minute5":
            res = V.minute5(_eng, _sym(a["s"]))
        elif method == "kline":
            period = a.get("period", "day")
            if not _kline_period_ok(period):
                raise ValueError("暂不支持该K线周期")
            res = V.kline(_eng, _sym(a["s"]), max(10, min(1000, int(a.get("limit", 300)))), period)
        elif method == "flow":
            res = V.flow(_eng, _sym(a["s"]))
        elif method == "chips":
            res = V.chips(_eng, _sym(a["s"]))
        elif method == "profile":
            res = V.profile(_eng, _sym(a["s"]))
        elif method == "news":
            sym = _sym(a["symbol"]) if a.get("symbol") else None
            res = V.news(_eng, sym)
        elif method == "regulation":
            res = V.regulation(_eng)
        elif method == "account":
            res = V.account(_eng)
        elif method == "orders":
            res = V.orders(_eng, today_only=not bool(a.get("all", False)))
        elif method == "fills":
            res = list(reversed(_eng.user_fills[-300:]))
        elif method == "order":
            r = _eng.place_order(a["symbol"], a["side"], a.get("type", "LIMIT"), a.get("price"), int(a["qty"]))
            if not r.get("ok"):
                return json.dumps({"ok": False, "err": r.get("err", "委托失败")}, ensure_ascii=False)
            res = r
        elif method == "cancel":
            r = _eng.cancel_order(int(a["oid"]))
            if not r.get("ok"):
                return json.dumps({"ok": False, "err": r.get("err", "撤单失败")}, ensure_ascii=False)
            res = r
        elif method == "cancel_all":
            sym = a.get("symbol")
            n = 0
            for o in list(_eng.user_orders.values()):
                if o["status"] in ("已报", "部成", "暂存") and (sym is None or o["symbol"] == sym):
                    if _eng.cancel_order(o["oid"]).get("ok"):
                        n += 1
            res = {"ok": True, "cancelled": n}
        elif method == "control":
            act = a["action"]
            val = a.get("value")
            if act == "pause":
                _eng.paused = True
                _eng.cancel_fast_forward()
            elif act == "resume":
                _eng.paused = False
            elif act == "speed":
                _eng.speed = max(0.25, min(60.0, float(val or 1.0)))
            elif act == "next_day":
                _eng.start_fast_forward(R.DAY_END, then="next_day")
            elif act == "jump_open":
                _eng.jump_to_open(4.0)
            elif act == "run_to_close":
                _eng.start_fast_forward(R.DAY_END)
            elif act == "auto_next_day":
                _eng.auto_next_day = bool(val)
            elif act == "reset_account":
                _eng.reset()
                _eng = SimEngine(state_file=_STATE_PATH, load_state=False)
                _eng.jump_to_open(4.0)
            else:
                raise ValueError("未知操作")
            res = V.status(_eng)
        elif method == "workbench":
            sym = _sym(a["symbol"]) if a.get("symbol") else None
            res = V.workbench(_eng, sym)
        elif method == "role_select":
            tier = a.get("tier")
            r = _eng.select_role(str(a.get("role_id", "main_force")), None if tier in (None, "") else int(tier),
                                 a.get("custom_cash"), bool(a.get("quick_deploy", False)), bool(a.get("reset", False)))
            if not r.get("ok"):
                return json.dumps({"ok": False, "err": r.get("err", "切换角色失败")}, ensure_ascii=False)
            res = r
        elif method == "deriv_action":
            r = _eng.deriv_action(str(a.get("action", "")), a)
            if not r.get("ok"):
                return json.dumps({"ok": False, "err": r.get("err", "操作失败")}, ensure_ascii=False)
            res = r
        elif method == "funding_action":
            r = _eng.funding_action(str(a.get("action", "")), a)
            if not r.get("ok"):
                return json.dumps({"ok": False, "err": r.get("err", "操作失败")}, ensure_ascii=False)
            res = r
        elif method == "quant_action":
            r = _eng.quant_action(str(a.get("action", "")), a)
            if not r.get("ok"):
                return json.dumps({"ok": False, "err": r.get("err", "操作失败")}, ensure_ascii=False)
            res = r
        elif method == "mm_action":
            r = _eng.mm_action(str(a.get("action", "")), a)
            if not r.get("ok"):
                return json.dumps({"ok": False, "err": r.get("err", "操作失败")}, ensure_ascii=False)
            res = r
        elif method == "guide_action":
            r = _eng.guide_action(str(a.get("action", "")), a)
            if not r.get("ok"):
                return json.dumps({"ok": False, "err": r.get("err", "操作失败")}, ensure_ascii=False)
            res = r
        # ---- v4 全市场接口：与 HTTP /api/market/table /api/search /api/breadth /api/watchlist /api/focus 同名同参
        elif method == "market_table":
            a2 = dict(a)
            a2["desc"] = bool(a.get("desc", True))
            a2["offset"] = int(a.get("offset") or 0)
            a2["limit"] = max(1, min(500, int(a.get("limit") or 100)))
            res = _call_kw_or_pos(_view("market_table"), ("board", "sort", "desc", "offset", "limit"), a2)
        elif method == "search":
            res = _call_kw_or_pos(_view("search"), ("q", "limit"), {"q": str(a.get("q", "")), "limit": int(a.get("limit") or 10)})
        elif method == "breadth":
            res = _view("breadth")(_eng)
        elif method == "watchlist":
            if not hasattr(_eng, "watchlist") or not hasattr(_eng, "watch"):
                raise ValueError("未知接口: watchlist")
            act = a.get("action")
            if a.get("symbol") and act in ("add", "remove"):
                s = _sym(a["symbol"]) if act == "add" else R.normalize_symbol(a["symbol"])
                res = list(_eng.watch(s, act))
            else:
                res = list(_eng.watchlist)
        elif method == "focus":
            s = _sym(a.get("symbol") or a.get("s") or "")
            res = V.book_l2(_eng, s)
        else:
            res = API.call(_eng, method, a)
        return json.dumps({"ok": True, "data": res}, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "err": str(exc)}, ensure_ascii=False)
`;

async function boot(savedState) {
  try {
    postBoot('正在下载 A 股行情快照与模拟内核…', 15);
    const bundleUrl = new URL('./sim-bundle.json', self.location.href).href;
    const bundlePromise = fetch(bundleUrl).then((r) => {
      if (!r.ok) throw new Error(`加载模拟数据包失败 (HTTP ${r.status})`);
      return r.json();
    });

    postBoot('正在加载 Python (WebAssembly) 运行环境…', 35);
    const cdnBase = loadPyodideScript();
    const [py, bundle] = await Promise.all([
      self.loadPyodide({ indexURL: cdnBase }),
      bundlePromise,
    ]);
    pyodide = py;

    // 全市场层（5000+ 只 A 股）依赖 numpy；Pyodide 需显式加载，失败则只跑精选股票
    postBoot('正在加载全市场计算库（numpy）…', 58);
    try {
      await pyodide.loadPackage('numpy');
    } catch (e) {
      // ignore: 引擎会退回精选股票模式
    }

    postBoot('正在挂载历史行情、十大股东快照与撮合引擎…', 65);
    for (const [relPath, content] of Object.entries(bundle.files)) {
      const full = '/app/' + relPath;
      const dir = full.slice(0, full.lastIndexOf('/'));
      pyodide.FS.mkdirTree(dir);
      pyodide.FS.writeFile(full, content, { encoding: 'utf8' });
    }
    pyodide.runPython('import sys; sys.path.insert(0, "/app")');

    postBoot('正在初始化全市场订单簿与对手盘…', 85);
    pyodide.runPython(BRIDGE_PY);
    const initFn = pyodide.globals.get('init_engine');
    initFn(savedState || null);
    initFn.destroy?.();
    tickFn = pyodide.globals.get('tick');
    makeFrameFn = pyodide.globals.get('make_frame');
    handleRpcFn = pyodide.globals.get('handle_rpc');
    exportStateFn = pyodide.globals.get('export_state');

    ready = true;
    postBoot('模拟撮合引擎已就绪', 100);
    self.postMessage({ type: 'ready' });
    pushFrame();
    startLoop();
  } catch (err) {
    self.postMessage({ type: 'boot_error', message: String(err?.message || err) });
  }
}

function pushFrame() {
  if (!ready || !makeFrameFn) return;
  try {
    const txt = makeFrameFn(subSymbol || '');
    self.postMessage({ type: 'frame', data: JSON.parse(txt) });
  } catch (e) {
    // ignore transient frame error
  }
}

function persistState() {
  if (!ready || !exportStateFn) return;
  try {
    const txt = exportStateFn();
    if (txt) self.postMessage({ type: 'save_state', state: txt });
  } catch (e) {
    // ignore
  }
}

function startLoop() {
  if (tickTimer !== null) clearInterval(tickTimer);
  lastPerf = performance.now();
  lastPush = lastPerf;
  lastSave = lastPerf;
  tickTimer = setInterval(() => {
    if (!ready || !tickFn) return;
    const now = performance.now();
    const dt = Math.min(1.0, Math.max(0.0, (now - lastPerf) / 1000.0));
    lastPerf = now;
    try {
      tickFn(dt);
    } catch (e) {
      // keep ticking
    }
    if (now - lastPush >= 500) {
      lastPush = now;
      pushFrame();
    }
    if (now - lastSave >= 15000) {
      lastSave = now;
      persistState();
    }
  }, 140);
}

self.onmessage = async (ev) => {
  const msg = ev.data || {};
  if (msg.type === 'boot') {
    await boot(msg.savedState || null);
    return;
  }
  if (msg.type === 'sub') {
    subSymbol = msg.symbol || '';
    if (ready) pushFrame();
    return;
  }
  if (msg.type === 'rpc') {
    const { id, method, args } = msg;
    if (!ready || !handleRpcFn) {
      self.postMessage({ type: 'rpc_res', id, ok: false, err: '引擎仍在启动中，请稍候…' });
      return;
    }
    try {
      const raw = handleRpcFn(method, JSON.stringify(args || {}));
      const parsed = JSON.parse(raw);
      self.postMessage({ type: 'rpc_res', id, ok: parsed.ok, data: parsed.data, err: parsed.err });
      if (method === 'watchlist' && args && args.action) persistState();
      if (method === 'order' || method === 'cancel' || method === 'cancel_all' || method === 'control') {
        pushFrame();
        if (method === 'control' && args?.action === 'reset_account') {
          self.postMessage({ type: 'clear_state' });
        } else if (method === 'control' && (args?.action === 'next_day' || args?.action === 'run_to_close')) {
          persistState();
        }
      }
    } catch (e) {
      self.postMessage({ type: 'rpc_res', id, ok: false, err: String(e?.message || e) });
    }
  }
};
