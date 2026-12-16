async function j<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init)
  const body = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error((body && (body.err || body.detail)) || `HTTP ${r.status}`)
  return body as T
}

export const api = {
  status: () => j<any>('/api/status'),
  stocks: () => j<any[]>('/api/stocks'),
  book: (s: string) => j<any>(`/api/book/${s}`),
  ticks: (s: string, n = 120) => j<any[]>(`/api/ticks/${s}?n=${n}`),
  minute: (s: string) => j<any>(`/api/minute/${s}`),
  kline: (s: string) => j<any[]>(`/api/kline/${s}?limit=400`),
  flow: (s: string) => j<any>(`/api/flow/${s}`),
  news: () => j<any[]>('/api/news'),
  regulation: () => j<any>('/api/regulation'),
  account: () => j<any>('/api/account'),
  orders: () => j<any[]>('/api/orders'),
  fills: () => j<any[]>('/api/fills'),
  order: (body: { symbol: string; side: string; type: string; price: number | null; qty: number }) =>
    j<any>('/api/order', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  cancel: (oid: number) =>
    j<any>('/api/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ oid }) }),
  cancelAll: (symbol?: string) =>
    j<any>('/api/cancel_all', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ symbol: symbol ?? null }) }),
  control: (action: string, value?: number) =>
    j<any>('/api/control', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, value: value ?? null }) }),
}

export function openSocket(onFrame: (m: any) => void, onState: (ok: boolean) => void): { sub: (s: string) => void; close: () => void } {
  let ws: WebSocket | null = null
  let symbol = ''
  let closed = false
  const connect = () => {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    ws = new WebSocket(`${proto}://${location.host}/ws`)
    ws.onopen = () => { onState(true); if (symbol) ws?.send(JSON.stringify({ sub: symbol })) }
    ws.onmessage = (e) => { try { onFrame(JSON.parse(e.data)) } catch { /* ignore */ } }
    ws.onclose = () => { onState(false); if (!closed) setTimeout(connect, 1500) }
    ws.onerror = () => ws?.close()
  }
  connect()
  return {
    sub: (s: string) => { symbol = s; if (ws && ws.readyState === 1) ws.send(JSON.stringify({ sub: s })) },
    close: () => { closed = true; ws?.close() },
  }
}

export const fmt = {
  p: (v: number | null | undefined, d = 2) => (v === null || v === undefined || Number.isNaN(v) ? '--' : v.toFixed(d)),
  pct: (v: number | null | undefined) => (v === null || v === undefined ? '--' : `${v > 0 ? '+' : ''}${v.toFixed(2)}%`),
  vol: (v: number) => (v >= 1e8 ? `${(v / 1e8).toFixed(2)}亿` : v >= 1e4 ? `${(v / 1e4).toFixed(2)}万` : `${Math.round(v)}`),
  amt: (v: number) => (Math.abs(v) >= 1e8 ? `${(v / 1e8).toFixed(2)}亿` : Math.abs(v) >= 1e4 ? `${(v / 1e4).toFixed(1)}万` : `${Math.round(v)}`),
  cls: (v: number, ref: number) => (v > ref + 1e-9 ? 'up' : v < ref - 1e-9 ? 'down' : 'flat'),
}
