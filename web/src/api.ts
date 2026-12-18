import type {
  Account, Bar, Breadth, Chips, FillRec, Flow, Frame, ListRow, MarketRow, MarketTable, Minute, Minute5, NewsItem,
  OrderRec, Profile, Quote, Regulation, SearchHit, Status, Tick, Workbench,
} from './types'
import { isStaticBrowserMode, workerBridge } from './workerClient'

/** 带 HTTP 状态码的错误（用于判断接口是否存在，便于降级） */
export class ApiError extends Error {
  status: number
  constructor(msg: string, status: number) { super(msg); this.status = status }
}

async function j<T>(url: string, init?: RequestInit): Promise<T> {
  let r: Response
  try {
    r = await fetch(url, init)
  } catch {
    throw new ApiError('无法连接模拟服务器', 0)
  }
  const body = await r.json().catch(() => ({}))
  if (!r.ok) {
    let msg = (body && (body.err || body.detail)) || `HTTP ${r.status}`
    if (Array.isArray(msg)) msg = msg.map((d: any) => d?.msg ?? String(d)).join('；')
    throw new ApiError(String(msg), r.status)
  }
  return body as T
}

const post = <T,>(url: string, body: unknown) =>
  j<T>(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export type Period = '1m' | '5m' | '15m' | '30m' | '60m' | 'day' | 'week' | 'month' | 'quarter' | 'year'
export type OrderType = 'LIMIT' | 'CP_BEST' | 'OWN_BEST' | 'IOC' | 'B5_IOC' | 'B5_TL' | 'FOK'
/** 报价表板块：自选/沪深京A/上证A/深证A/创业板/科创板/北证A/ST/持仓（us 为美股，后端不支持时前端降级） */
export type Board = 'watch' | 'all' | 'sh' | 'sz' | 'cyb' | 'kcb' | 'bj' | 'st' | 'hold' | 'us'
export type SortKey = 'pct' | 'price' | 'change' | 'volume' | 'amount' | 'turnover' | 'vol_ratio' | 'amplitude' | 'speed' | 'code' | 'float_cap' | 'total_cap'

const staticMode = isStaticBrowserMode()

const rpc = <T,>(name: string, args: Record<string, unknown> = {}) => workerBridge.rpc<T>(name, args)

/** 接口缺失（旧后端 / Pyodide 引擎没有该函数）→ 走前端降级 */
function isMissing(e: unknown): boolean {
  if (e instanceof ApiError) return e.status === 404 || e.status === 405 || e.status === 501
  const m = String((e as any)?.message ?? e)
  return m.includes('未知接口') || m.includes('Unknown method')
}
const isBadRequest = (e: unknown) => e instanceof ApiError && (e.status === 400 || e.status === 422)

// ------------------------------------------------------------------ fallback data (旧后端没有 /api/market/table 等接口时)

let stocksCache: { at: number; rows: ListRow[]; p: Promise<ListRow[]> | null } = { at: 0, rows: [], p: null }

/** 全部股票列表（带 1.5s 缓存，仅降级时使用） */
export function allStocks(maxAge = 1500): Promise<ListRow[]> {
  const now = Date.now()
  if (now - stocksCache.at < maxAge && stocksCache.rows.length) return Promise.resolve(stocksCache.rows)
  if (stocksCache.p) return stocksCache.p
  const p = (staticMode ? rpc<ListRow[]>('stocks') : j<ListRow[]>('/api/stocks'))
    .then((rows) => { stocksCache = { at: Date.now(), rows, p: null }; return rows })
    .catch((e) => { stocksCache.p = null; throw e })
  stocksCache.p = p
  return p
}

const isST = (r: { name: string; board: string }) => r.board === 'ST' || /ST/i.test(r.name)

const BOARD_FILTER: Record<Exclude<Board, 'watch' | 'hold'>, (r: ListRow) => boolean> = {
  all: (r) => r.board !== 'US',
  sh: (r) => r.exchange === 'SH' && r.board !== 'US',
  sz: (r) => r.exchange === 'SZ',
  cyb: (r) => r.board === 'CHINEXT',
  kcb: (r) => r.board === 'STAR',
  bj: (r) => r.board === 'BSE' || r.exchange === 'BJ',
  st: (r) => isST(r),
  us: (r) => r.board === 'US',
}

const SORT_FIELD: Record<SortKey, (r: ListRow) => number | string> = {
  pct: (r) => (r.suspended ? -1e9 : r.pct),
  price: (r) => r.price,
  change: (r) => r.change,
  volume: (r) => r.volume,
  amount: (r) => r.amount,
  turnover: (r) => r.turnover,
  vol_ratio: (r) => r.vol_ratio,
  amplitude: (r) => r.amplitude,
  speed: (r) => r.speed5,
  code: (r) => r.code,
  float_cap: (r) => (r as MarketRow).float_cap ?? 0,
  total_cap: (r) => (r as MarketRow).total_cap ?? 0,
}

export interface TableQuery { board: Board; sort: SortKey | ''; desc: boolean; offset: number; limit: number }
export interface FallbackCtx { watch: string[]; hold: string[] }

function toMarketRow(r: ListRow): MarketRow {
  const m = r as Partial<MarketRow>
  return {
    ...r,
    industry: m.industry ?? r.sector ?? '',
    float_cap: m.float_cap ?? NaN,
    total_cap: m.total_cap ?? NaN,
    l1: m.l1 ?? false,
    py: m.py ?? pinyinAbbr(r.name),
  }
}

async function fallbackTable(q: TableQuery, ctx: FallbackCtx): Promise<MarketTable> {
  const all = await allStocks()
  let rows: ListRow[]
  if (q.board === 'watch') {
    const idx = new Map(ctx.watch.map((s, i) => [s, i]))
    rows = all.filter((r) => idx.has(r.symbol)).sort((a, b) => idx.get(a.symbol)! - idx.get(b.symbol)!)
  } else if (q.board === 'hold') {
    const h = new Set(ctx.hold)
    rows = all.filter((r) => h.has(r.symbol))
  } else {
    rows = all.filter(BOARD_FILTER[q.board] ?? BOARD_FILTER.all)
  }
  if (q.sort) {
    const f = SORT_FIELD[q.sort]
    const dir = q.desc ? -1 : 1
    rows = [...rows].sort((a, b) => {
      const va = f(a), vb = f(b)
      if (typeof va === 'string' || typeof vb === 'string') return String(va).localeCompare(String(vb)) * dir
      return ((va as number) - (vb as number)) * dir
    })
  } else if (q.board !== 'watch') {
    rows = [...rows].sort((a, b) => a.code.localeCompare(b.code))
  }
  return {
    total: rows.length, offset: q.offset, board: q.board, sort: q.sort, desc: q.desc,
    rows: rows.slice(q.offset, q.offset + q.limit).map(toMarketRow),
  }
}

function fallbackBreadth(rows: ListRow[]): Breadth {
  const b: Breadth = { up: 0, down: 0, flat: 0, limit_up: 0, limit_down: 0, amount: 0, total: 0 }
  for (const r of rows) {
    if (r.board === 'US') continue
    b.total += 1
    b.amount += r.amount || 0
    if (r.suspended || !r.volume) { b.flat += 1; continue }
    if (r.pct > 0) b.up += 1
    else if (r.pct < 0) b.down += 1
    else b.flat += 1
    if (r.sealed_up) b.limit_up += 1
    if (r.sealed_dn) b.limit_down += 1
  }
  return b
}

// 已知缺失的接口：缺失后每 30s 再探测一次（后端可能在页面打开期间升级）
const missing = new Map<string, number>()
const isKnownMissing = (k: string) => { const t = missing.get(k); return t !== undefined && Date.now() - t < 30000 }

// 通过 FastAPI 的 /openapi.json 得知后端有哪些接口，避免对不存在的接口发请求（控制台不报 404）
const PATH_OF: Record<string, string> = {
  market_table: '/api/market/table', search: '/api/search', breadth: '/api/breadth', watchlist: '/api/watchlist', focus: '/api/focus',
}
const routeCaps: { at: number; paths: Set<string> | null; p: Promise<void> | null } = { at: 0, paths: null, p: null }
async function hasEndpoint(key: string): Promise<boolean> {
  if (staticMode) return !isKnownMissing(key)
  if (isKnownMissing(key)) return false
  if (Date.now() - routeCaps.at > 30000 && !routeCaps.p) {
    routeCaps.p = fetch('/openapi.json')
      .then((r) => (r.ok ? r.json() : null))
      .then((spec) => { routeCaps.paths = spec?.paths ? new Set(Object.keys(spec.paths)) : null })
      .catch(() => { routeCaps.paths = null })
      .finally(() => { routeCaps.at = Date.now(); routeCaps.p = null })
  }
  if (routeCaps.p) await routeCaps.p
  return routeCaps.paths ? routeCaps.paths.has(PATH_OF[key]) : true
}

async function withFallback<T>(key: string, real: () => Promise<T>, fb: () => Promise<T>, fbOnBadRequest = false): Promise<T> {
  if (!(await hasEndpoint(key))) return fb()
  try {
    const v = await real()
    missing.delete(key)
    return v
  } catch (e) {
    if (isMissing(e)) { missing.set(key, Date.now()); return fb() }
    if (fbOnBadRequest && isBadRequest(e)) return fb()
    throw e
  }
}

export const apiCaps = {
  tableMissing: () => isKnownMissing('market_table') || (!staticMode && routeCaps.paths !== null && !routeCaps.paths.has(PATH_OF.market_table)),
}

const LS_WATCH = 'sim.watch.v4'

export function loadLocalWatch(): string[] | null {
  try {
    const v = JSON.parse(localStorage.getItem(LS_WATCH) || localStorage.getItem('sim.watch.v3') || 'null')
    return Array.isArray(v) ? v.filter((x) => typeof x === 'string') : null
  } catch { return null }
}
export function saveLocalWatch(w: string[]) {
  try { localStorage.setItem(LS_WATCH, JSON.stringify(w)) } catch { /* quota */ }
}

const qs = (o: Record<string, string | number | boolean | undefined>) =>
  Object.entries(o).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join('&')

export const api = {
  status: () => (staticMode ? rpc<Status>('status') : j<Status>('/api/status')),
  stocks: () => allStocks(0),
  quote: (s: string) => (staticMode ? rpc<Quote>('quote', { s }) : j<Quote>(`/api/quote/${s}`)),
  book: (s: string) => (staticMode ? rpc<Quote>('book', { s }) : j<Quote>(`/api/book/${s}`)),
  ticks: (s: string, n = 120) => (staticMode ? rpc<Tick[]>('ticks', { s, n }) : j<Tick[]>(`/api/ticks/${s}?n=${n}`)),
  minute: (s: string) => (staticMode ? rpc<Minute>('minute', { s }) : j<Minute>(`/api/minute/${s}`)),
  minute5: (s: string) => (staticMode ? rpc<Minute5>('minute5', { s }) : j<Minute5>(`/api/minute5/${s}`)),
  kline: (s: string, period: Period = 'day', limit = 300) =>
    staticMode ? rpc<Bar[]>('kline', { s, period, limit }) : j<Bar[]>(`/api/kline/${s}?period=${period}&limit=${limit}`),
  flow: (s: string) => (staticMode ? rpc<Flow>('flow', { s }) : j<Flow>(`/api/flow/${s}`)),
  chips: (s: string) => (staticMode ? rpc<Chips>('chips', { s }) : j<Chips>(`/api/chips/${s}`)),
  profile: (s: string) => (staticMode ? rpc<Profile>('profile', { s }) : j<Profile>(`/api/profile/${s}`)),
  news: (symbol?: string) =>
    staticMode ? rpc<NewsItem[]>('news', { symbol: symbol ?? null }) : j<NewsItem[]>(symbol ? `/api/news?symbol=${symbol}` : '/api/news'),
  regulation: () => (staticMode ? rpc<Regulation>('regulation') : j<Regulation>('/api/regulation')),
  account: () => (staticMode ? rpc<Account>('account') : j<Account>('/api/account')),
  orders: (all = false) => (staticMode ? rpc<OrderRec[]>('orders', { all }) : j<OrderRec[]>(all ? '/api/orders?all=true' : '/api/orders')),
  fills: () => (staticMode ? rpc<FillRec[]>('fills') : j<FillRec[]>('/api/fills')),
  order: (body: { symbol: string; side: 'BUY' | 'SELL'; type: OrderType; price: number | null; qty: number; role?: string }) =>
    staticMode ? rpc<{ ok: boolean; order: OrderRec }>('order', body) : post<{ ok: boolean; order: OrderRec }>('/api/order', body),
  cancel: (oid: number) => (staticMode ? rpc<{ ok: boolean; order?: OrderRec }>('cancel', { oid }) : post<{ ok: boolean; order?: OrderRec }>('/api/cancel', { oid })),
  cancelAll: (symbol?: string | null) =>
    staticMode ? rpc<{ ok: boolean; cancelled: number }>('cancel_all', { symbol: symbol ?? null }) : post<{ ok: boolean; cancelled: number }>('/api/cancel_all', { symbol: symbol ?? null }),
  control: (action: string, value?: number | boolean) =>
    staticMode
      ? rpc<Status>('control', { action, value: value === undefined ? null : value })
      : post<Status>('/api/control', { action, value: value === undefined ? null : value }),
  workbench: (symbol?: string) =>
    staticMode
      ? rpc<Workbench>('workbench', { symbol: symbol ?? null })
      : j<Workbench>(symbol ? `/api/workbench?symbol=${symbol}` : '/api/workbench'),
  roleSelect: (body: { role_id: string; tier: number; custom_cash?: number; quick_deploy?: boolean }) =>
    staticMode ? rpc<any>('role_select', body) : post<any>('/api/role/select', body),
  derivAction: (body: Record<string, unknown>) =>
    staticMode ? rpc<any>('deriv_action', body) : post<any>('/api/deriv/action', body),
  fundingAction: (body: Record<string, unknown>) =>
    staticMode ? rpc<any>('funding_action', body) : post<any>('/api/funding/action', body),
  quantAction: (body: Record<string, unknown>) =>
    staticMode ? rpc<any>('quant_action', body) : post<any>('/api/quant/action', body),
  mmAction: (body: Record<string, unknown>) =>
    staticMode ? rpc<any>('mm_action', body) : post<any>('/api/mm/action', body),
  guideAction: (body: Record<string, unknown>) =>
    staticMode ? rpc<any>('guide_action', body) : post<any>('/api/guide/action', body),

  /** 共享接口：本地服务器 /api/x/<method>，网页版走 Pyodide 同名方法（规则卡、身份账户、龙虎榜、实盘…） */
  x: <T = any,>(method: string, args: Record<string, unknown> = {}, write = false): Promise<T> => {
    if (staticMode) return rpc<T>(method, args)
    if (write) return post<T>(`/api/x/${method}`, args)
    const q = Object.entries(args).filter(([, v]) => v !== undefined && v !== null && v !== '')
      .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`).join('&')
    return j<T>(q ? `/api/x/${method}?${q}` : `/api/x/${method}`)
  },

  // ---------------------------------------------------------------- v4 全市场接口（缺失时降级）
  /** 报价表窗口：服务端排序 + 分页 */
  marketTable: (q: TableQuery, ctx: FallbackCtx): Promise<MarketTable> => {
    // 未选排序列时：自选股 / 持仓股保持用户顺序（sort=order），其余板块按代码升序（同花顺默认）
    const sort = q.sort || (q.board === 'watch' || q.board === 'hold' ? 'order' : 'code')
    const desc = q.sort ? q.desc : false
    const args = { board: q.board, sort, desc: desc ? 1 : 0, offset: q.offset, limit: q.limit }
    return withFallback(
      'market_table',
      () => (staticMode
        ? rpc<MarketTable>('market_table', { board: q.board, sort, desc, offset: q.offset, limit: q.limit })
        : j<MarketTable>(`/api/market/table?${qs(args)}`)),
      () => fallbackTable(q, ctx),
      true,   // 例如 board=us 后端不支持 → 前端过滤
    )
  },
  /** 键盘精灵：代码 / 名称 / 拼音 */
  search: (q: string, limit = 10): Promise<SearchHit[]> =>
    withFallback(
      'search',
      () => (staticMode ? rpc<SearchHit[]>('search', { q, limit }) : j<SearchHit[]>(`/api/search?${qs({ q, limit })}`)),
      async () => searchStocks(await allStocks(5000), q, limit).map((r) => ({
        symbol: r.symbol, code: r.code, name: r.name, py: pinyinAbbr(r.name), board_cn: r.board_cn,
      })),
    ),
  /** 涨跌家数 / 涨跌停 / 成交额 */
  breadth: (): Promise<Breadth> =>
    withFallback(
      'breadth',
      () => (staticMode ? rpc<Breadth>('breadth') : j<Breadth>('/api/breadth')),
      async () => fallbackBreadth(await allStocks(2500)),
    ),
  /** 自选股（服务端），不支持时返回 null 由调用方用本地存储 */
  watchlistGet: async (): Promise<string[] | null> => {
    if (!(await hasEndpoint('watchlist'))) return null
    try {
      const r = await (staticMode ? rpc<string[]>('watchlist', {}) : j<string[]>('/api/watchlist'))
      missing.delete('watchlist')
      return Array.isArray(r) ? r : null
    } catch (e) {
      if (isMissing(e)) missing.set('watchlist', Date.now())
      return null
    }
  },
  watchlistEdit: async (symbol: string, action: 'add' | 'remove'): Promise<string[] | null> => {
    if (!(await hasEndpoint('watchlist'))) return null
    try {
      const r = await (staticMode ? rpc<any>('watchlist', { symbol, action }) : post<any>('/api/watchlist', { symbol, action }))
      return Array.isArray(r) ? r : Array.isArray(r?.watchlist) ? r.watchlist : null
    } catch (e) {
      if (isMissing(e)) missing.set('watchlist', Date.now())
      return null
    }
  },
  /** 打开个股 / 选中股票变化时调用：服务端把该股切换为完整订单簿撮合 */
  focus: async (symbol: string): Promise<Quote | null> => {
    if (!(await hasEndpoint('focus'))) return null
    try {
      return await (staticMode ? rpc<Quote>('focus', { symbol }) : post<Quote>('/api/focus', { symbol }))
    } catch (e) {
      if (isMissing(e)) missing.set('focus', Date.now())
      return null
    }
  },
}

export function openSocket(onFrame: (m: Frame) => void, onState: (ok: boolean) => void): { sub: (s: string) => void; close: () => void } {
  if (staticMode) return workerBridge.openSocket(onFrame, onState)
  let ws: WebSocket | null = null
  let symbol = ''
  let closed = false
  let timer = 0
  const connect = () => {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    ws = new WebSocket(`${proto}://${location.host}/ws`)
    ws.onopen = () => { onState(true); if (symbol) ws?.send(JSON.stringify({ sub: symbol })) }
    ws.onmessage = (e) => { try { const m = JSON.parse(e.data); if (m?.type === 'frame') onFrame(m) } catch { /* ignore */ } }
    ws.onclose = () => { onState(false); if (!closed) timer = window.setTimeout(connect, 1500) }
    ws.onerror = () => ws?.close()
  }
  connect()
  return {
    sub: (s: string) => { symbol = s; if (ws && ws.readyState === 1) ws.send(JSON.stringify({ sub: s })) },
    close: () => { closed = true; clearTimeout(timer); ws?.close() },
  }
}

// ------------------------------------------------------------------ formatting

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)
export { isNum }

export const fmt = {
  /** price */
  p: (v: number | null | undefined, d = 2) => (isNum(v) ? v.toFixed(d) : '--'),
  /** signed percent, e.g. +1.23% */
  pct: (v: number | null | undefined, d = 2) => (isNum(v) ? `${v > 0 ? '+' : ''}${v.toFixed(d)}%` : '--'),
  /** signed number without % (报价表涨幅列), e.g. +1.23 */
  chg: (v: number | null | undefined, d = 2) => (isNum(v) ? `${v > 0 ? '+' : ''}${v.toFixed(d)}` : '--'),
  /** plain percent */
  pp: (v: number | null | undefined, d = 2) => (isNum(v) ? `${v.toFixed(d)}%` : '--'),
  /** large count (手 / 股 / 元) → 万 / 亿 */
  big: (v: number | null | undefined, d = 2) => {
    if (!isNum(v)) return '--'
    const a = Math.abs(v)
    if (a >= 1e12) return `${(v / 1e12).toFixed(d)}万亿`
    if (a >= 1e8) return `${(v / 1e8).toFixed(d)}亿`
    if (a >= 1e4) return `${(v / 1e4).toFixed(d)}万`
    return `${Math.round(v)}`
  },
  /** signed money with unit */
  money: (v: number | null | undefined, d = 2) => (isNum(v) ? `${v > 0 ? '+' : v < 0 ? '-' : ''}${fmt.big(Math.abs(v), d)}` : '--'),
  /** 1234567.8 → 1,234,567.80 */
  cash: (v: number | null | undefined, d = 2) =>
    isNum(v) ? v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }) : '--',
  int: (v: number | null | undefined) => (isNum(v) ? Math.round(v).toLocaleString('en-US') : '--'),
  /** 0 → '--' (报价表空值) */
  z: (v: number | null | undefined, d = 2) => (isNum(v) && v !== 0 ? v.toFixed(d) : '--'),
}

/** 'up' | 'down' | 'flat' relative to a reference */
export const cls = (v: number | null | undefined, ref: number | null | undefined) =>
  !isNum(v) || !isNum(ref) ? 'flat' : v > ref + 1e-9 ? 'up' : v < ref - 1e-9 ? 'down' : 'flat'
export const sgn = (v: number | null | undefined) => cls(v, 0)

export const WEEK = ['日', '一', '二', '三', '四', '五', '六']
export const weekday = (date: string) => {
  const d = new Date(`${date.slice(0, 10)}T00:00:00`)
  return Number.isNaN(d.getTime()) ? '' : `星期${WEEK[d.getDay()]}`
}
export const weekShort = (date: string) => {
  const d = new Date(`${date.slice(0, 10)}T00:00:00`)
  return Number.isNaN(d.getTime()) ? '' : `周${WEEK[d.getDay()]}`
}

export const ORDER_TYPE_CN: Record<string, string> = {
  LIMIT: '限价委托',
  CP_BEST: '对手方最优价格',
  OWN_BEST: '本方最优价格',
  IOC: '即时成交剩余撤销',
  B5_IOC: '最优五档即时成交剩余撤销',
  B5_TL: '最优五档即时成交剩余转限价',
  FOK: '全额成交或撤销',
}

export const OPEN_STATUS = ['已报', '部成', '暂存']

// ------------------------------------------------------------------ pinyin initials (键盘精灵本地降级)

const PY_LETTERS = 'ABCDEFGHJKLMNOPQRSTWXYZ'
const PY_BOUNDS = [...'吖八嚓咑妸发旮哈丌咔垃妈拏噢妑七呥仨他屲夕丫帀']
// 股票简称里常见的多音字
const PY_FIX: Record<string, string> = { 行: 'H', 长: 'C', 重: 'C', 厦: 'X', 藏: 'Z', 朝: 'C', 乐: 'L', 沈: 'S' }
let collator: Intl.Collator | null = null
const pyCache = new Map<string, string>()

function pyInitial(ch: string): string {
  if (/[a-z0-9]/i.test(ch)) return ch.toUpperCase()
  if (!/[\u4e00-\u9fff]/.test(ch)) return ''
  if (PY_FIX[ch]) return PY_FIX[ch]
  try {
    collator ??= new Intl.Collator('zh-Hans-CN')
    for (let i = PY_BOUNDS.length - 1; i >= 0; i--) if (collator.compare(ch, PY_BOUNDS[i]) >= 0) return PY_LETTERS[i]
  } catch { /* no ICU */ }
  return ''
}

/** 贵州茅台 → GZMT */
export function pinyinAbbr(name: string): string {
  let v = pyCache.get(name)
  if (v === undefined) {
    v = [...name].map(pyInitial).join('')
    pyCache.set(name, v)
  }
  return v
}

/** 键盘精灵 matching: code prefix, name substring, pinyin initials, symbol */
export function searchStocks<T extends { symbol: string; code: string; name: string }>(rows: T[], kw: string, limit = 10): T[] {
  const k = kw.trim().toLowerCase()
  if (!k) return rows.slice(0, limit)
  const scored: [number, T][] = []
  for (const r of rows) {
    const py = pinyinAbbr(r.name).toLowerCase()
    const code = r.code.toLowerCase()
    const sym = r.symbol.toLowerCase()
    let s = -1
    if (code.startsWith(k)) s = 0
    else if (py.startsWith(k)) s = 1
    else if (r.name.toLowerCase().includes(k)) s = 2
    else if (code.includes(k) || sym.includes(k)) s = 3
    else if (py.includes(k)) s = 4
    if (s >= 0) scored.push([s, r])
  }
  scored.sort((a, b) => a[0] - b[0] || a[1].code.localeCompare(b[1].code))
  return scored.slice(0, limit).map((x) => x[1])
}

/** board badge for list rows */
export function boardTag(board_cn: string | undefined, name = '', board = ''): string | null {
  if (board === 'US' || board_cn === '美股') return '美'
  if (/ST/i.test(name) || board === 'ST') return 'ST'
  if (board === 'STAR' || board_cn === '科创板') return '科'
  if (board === 'CHINEXT' || board_cn === '创业板') return '创'
  if (board === 'BSE' || board_cn === '北交所') return '北'
  return null
}

/** 价格精度：A 股 2 位；（预留 ETF 3 位） */
export const pxDigits = (_sym?: string) => 2
