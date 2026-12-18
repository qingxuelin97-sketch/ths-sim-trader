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
from pathlib import Path
from simcore import rules as R
from simcore import views as V
from simcore import api as API
from simcore.checkpoint import dump
from simcore.engine import SimEngine

_STATE_PATH = Path("/tmp/ths_sim_v2_state.json")
_eng = None

def init_engine(saved_json=None):
    global _eng
    if saved_json:
        _STATE_PATH.write_text(saved_json, encoding="utf-8")
        _eng = SimEngine(state_file=_STATE_PATH)
        _eng.state_file = None  # storage belongs to the worker
        _STATE_PATH.unlink()
    else:
        _eng = SimEngine(state_file=None)
    if not saved_json or (_eng.t == 0 and _eng.prof.statement.migrated and not _eng.paused and not _eng._user_in_auction()):
        _eng.jump_to_open(4.0)
    return True

def export_state():
    return dump(_eng)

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
            if a.get("role") and a["role"] != _eng.active_role:
                raise ValueError("账户已切换，请重新确认委托")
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
            elif act == "save":
                pass  # IndexedDB commit is awaited in the RPC handler
            elif act == "reset_account":
                _eng = SimEngine(state_file=None)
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

// A full checkpoint is larger than localStorage. Save one atomic record per site.
let database = null;
const saveKey = new URL('.', self.location.href).pathname;
function openStore() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open('ths-sim', 1);
    req.onupgradeneeded = () => req.result.createObjectStore('checkpoints');
    req.onerror = () => reject(req.error);
    req.onblocked = () => reject(new Error('无法打开存档，请关闭其他模拟交易标签页后重试'));
    req.onsuccess = () => resolve(req.result);
  });
}

function checkpoint(value) {
  return new Promise((resolve, reject) => {
    if (!database) return reject(new Error('浏览器存储不可用'));
    const tx = database.transaction('checkpoints', value === undefined ? 'readonly' : 'readwrite');
    const store = tx.objectStore('checkpoints');
    const req = value === undefined ? store.get(saveKey) : store.put(value, saveKey);
    tx.oncomplete = () => resolve(req.result);
    tx.onabort = () => reject(tx.error || new Error('存档被中断'));
  });
}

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
    try {
      database = await openStore();
      savedState = (await checkpoint()) ?? savedState;
    } catch (err) {
      database = null; // protect any existing record if the read failed
      self.postMessage({ type: 'save_error', message: String(err) });
    }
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

let pendingSave;
async function persistState() {
  clearTimeout(pendingSave);
  if (!ready || !exportStateFn) return;
  lastSave = performance.now();
  try {
    await checkpoint(exportStateFn());
    self.postMessage({ type: 'saved' });
  } catch (e) {
    self.postMessage({ type: 'save_error', message: String(e) });
    throw e;
  }
}

function scheduleSave(delay = 600) {
  clearTimeout(pendingSave);
  pendingSave = setTimeout(() => persistState().catch(() => {}), delay);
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
    if (now - lastSave >= 30000) {
      persistState().catch(() => {});
    }
  }, 140);
}

self.onmessage = async (ev) => {
  const msg = ev.data || {};
  if (msg.type === 'boot') {
    await boot(msg.savedState || null);
    return;
  }
  if (msg.type === 'save') {
    if (ready) scheduleSave(0);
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
      if (parsed.ok && method === 'control' && ['save', 'reset_account', 'pause'].includes(args?.action)) {
        await persistState();
      } else if (parsed.ok && (['order', 'cancel', 'cancel_all', 'role_select', 'role_switch',
          'deriv_action', 'funding_action', 'quant_action', 'mm_action', 'guide_action', 'control'].includes(method)
          || (['watchlist', 'algo', 'sandbox', 'live'].includes(method) && args?.action
              && !['list', 'quote', 'view', 'status', 'ingest'].includes(args.action)))) {
        scheduleSave();
      }
      self.postMessage({ type: 'rpc_res', id, ok: parsed.ok, data: parsed.data, err: parsed.err });
      if (['order', 'cancel', 'cancel_all', 'control'].includes(method)) pushFrame();
    } catch (e) {
      self.postMessage({ type: 'rpc_res', id, ok: false, err: String(e?.message || e) });
    }
  }
};
