import type {
  Account, Bar, Chips, FillRec, Flow, Frame, ListRow, Minute, Minute5, NewsItem, OrderRec, Profile, Quote,
  Regulation, Status, Tick, Workbench,
} from './types'
import { isStaticBrowserMode, workerBridge } from './workerClient'

async function j<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init)
  const body = await r.json().catch(() => ({}))
  if (!r.ok) {
    let msg = (body && (body.err || body.detail)) || `HTTP ${r.status}`
    if (Array.isArray(msg)) msg = msg.map((d: any) => d?.msg ?? String(d)).join('；')
    throw new Error(String(msg))
  }
  return body as T
}

const post = <T,>(url: string, body: unknown) =>
  j<T>(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export type Period = 'day' | 'week' | 'month'
export type OrderType = 'LIMIT' | 'CP_BEST' | 'OWN_BEST' | 'IOC' | 'B5_IOC' | 'B5_TL' | 'FOK'

const staticMode = isStaticBrowserMode()

export const api = {
  status: () => (staticMode ? workerBridge.rpc<Status>('status') : j<Status>('/api/status')),
  stocks: () => (staticMode ? workerBridge.rpc<ListRow[]>('stocks') : j<ListRow[]>('/api/stocks')),
  quote: (s: string) => (staticMode ? workerBridge.rpc<Quote>('quote', { s }) : j<Quote>(`/api/quote/${s}`)),
  book: (s: string) => (staticMode ? workerBridge.rpc<Quote>('book', { s }) : j<Quote>(`/api/book/${s}`)),
  ticks: (s: string, n = 120) => (staticMode ? workerBridge.rpc<Tick[]>('ticks', { s, n }) : j<Tick[]>(`/api/ticks/${s}?n=${n}`)),
  minute: (s: string) => (staticMode ? workerBridge.rpc<Minute>('minute', { s }) : j<Minute>(`/api/minute/${s}`)),
  minute5: (s: string) => (staticMode ? workerBridge.rpc<Minute5>('minute5', { s }) : j<Minute5>(`/api/minute5/${s}`)),
  kline: (s: string, period: Period = 'day', limit = 300) =>
    staticMode ? workerBridge.rpc<Bar[]>('kline', { s, period, limit }) : j<Bar[]>(`/api/kline/${s}?period=${period}&limit=${limit}`),
  flow: (s: string) => (staticMode ? workerBridge.rpc<Flow>('flow', { s }) : j<Flow>(`/api/flow/${s}`)),
  chips: (s: string) => (staticMode ? workerBridge.rpc<Chips>('chips', { s }) : j<Chips>(`/api/chips/${s}`)),
  profile: (s: string) => (staticMode ? workerBridge.rpc<Profile>('profile', { s }) : j<Profile>(`/api/profile/${s}`)),
  news: (symbol?: string) =>
    staticMode ? workerBridge.rpc<NewsItem[]>('news', { symbol: symbol ?? null }) : j<NewsItem[]>(symbol ? `/api/news?symbol=${symbol}` : '/api/news'),
  regulation: () => (staticMode ? workerBridge.rpc<Regulation>('regulation') : j<Regulation>('/api/regulation')),
  account: () => (staticMode ? workerBridge.rpc<Account>('account') : j<Account>('/api/account')),
  orders: (all = false) => (staticMode ? workerBridge.rpc<OrderRec[]>('orders', { all }) : j<OrderRec[]>(all ? '/api/orders?all=true' : '/api/orders')),
  fills: () => (staticMode ? workerBridge.rpc<FillRec[]>('fills') : j<FillRec[]>('/api/fills')),
  order: (body: { symbol: string; side: 'BUY' | 'SELL'; type: OrderType; price: number | null; qty: number }) =>
    staticMode ? workerBridge.rpc<{ ok: boolean; order: OrderRec }>('order', body) : post<{ ok: boolean; order: OrderRec }>('/api/order', body),
  cancel: (oid: number) => (staticMode ? workerBridge.rpc<{ ok: boolean; order?: OrderRec }>('cancel', { oid }) : post<{ ok: boolean; order?: OrderRec }>('/api/cancel', { oid })),
  cancelAll: (symbol?: string | null) =>
    staticMode ? workerBridge.rpc<{ ok: boolean; cancelled: number }>('cancel_all', { symbol: symbol ?? null }) : post<{ ok: boolean; cancelled: number }>('/api/cancel_all', { symbol: symbol ?? null }),
  control: (action: string, value?: number | boolean) =>
    staticMode
      ? workerBridge.rpc<Status>('control', { action, value: value === undefined ? null : value })
      : post<Status>('/api/control', { action, value: value === undefined ? null : value }),
  workbench: (symbol?: string) =>
    staticMode
      ? workerBridge.rpc<Workbench>('workbench', { symbol: symbol ?? null })
      : j<Workbench>(symbol ? `/api/workbench?symbol=${symbol}` : '/api/workbench'),
  roleSelect: (body: { role_id: string; tier: number; custom_cash?: number; quick_deploy?: boolean }) =>
    staticMode ? workerBridge.rpc<any>('role_select', body) : post<any>('/api/role/select', body),
  derivAction: (body: Record<string, unknown>) =>
    staticMode ? workerBridge.rpc<any>('deriv_action', body) : post<any>('/api/deriv/action', body),
  fundingAction: (body: Record<string, unknown>) =>
    staticMode ? workerBridge.rpc<any>('funding_action', body) : post<any>('/api/funding/action', body),
  quantAction: (body: Record<string, unknown>) =>
    staticMode ? workerBridge.rpc<any>('quant_action', body) : post<any>('/api/quant/action', body),
  mmAction: (body: Record<string, unknown>) =>
    staticMode ? workerBridge.rpc<any>('mm_action', body) : post<any>('/api/mm/action', body),
  guideAction: (body: Record<string, unknown>) =>
    staticMode ? workerBridge.rpc<any>('guide_action', body) : post<any>('/api/guide/action', body),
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

export const fmt = {
  /** price */
  p: (v: number | null | undefined, d = 2) => (isNum(v) ? v.toFixed(d) : '--'),
  /** signed percent, e.g. +1.23% */
  pct: (v: number | null | undefined, d = 2) => (isNum(v) ? `${v > 0 ? '+' : ''}${v.toFixed(d)}%` : '--'),
  /** signed number, e.g. +0.12 */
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
  int: (v: number | null | undefined) => (isNum(v) ? v.toLocaleString('en-US') : '--'),
}

/** 'up' | 'down' | 'flat' relative to a reference */
export const cls = (v: number | null | undefined, ref: number | null | undefined) =>
  !isNum(v) || !isNum(ref) ? 'flat' : v > ref + 1e-9 ? 'up' : v < ref - 1e-9 ? 'down' : 'flat'
export const sgn = (v: number | null | undefined) => cls(v, 0)

export const WEEK = ['日', '一', '二', '三', '四', '五', '六']
export const weekday = (date: string) => {
  const d = new Date(`${date}T00:00:00`)
  return Number.isNaN(d.getTime()) ? '' : `星期${WEEK[d.getDay()]}`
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

// ------------------------------------------------------------------ pinyin initials (键盘精灵)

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
  scored.sort((a, b) => a[0] - b[0])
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
