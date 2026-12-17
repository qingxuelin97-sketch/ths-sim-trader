import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode, MutableRefObject } from 'react'
import { api, openSocket, OPEN_STATUS } from './api'
import { syncChartTheme, type ColorPalette, type ThemeName } from './components/charts/canvas'
import type {
  Account, FillRec, Frame, ListRow, Minute, MinutePoint, OrderRec, Quote, Regulation, Status, Tick, UserEvent, Workbench,
} from './types'

export type ToastKind = 'buy' | 'sell' | 'ok' | 'info' | 'warn' | 'error'
export interface Toast { id: number; kind: ToastKind; title: string; text?: string }

/** 5 top-level primary categories (五大主栏目) */
export type PrimaryNav = 'portfolio' | 'markets' | 'trade' | 'pro' | 'review'
export type PortfolioSub = 'holdings' | 'orders' | 'fills' | 'nonspot'
export type ProSub = 'role' | 'quant' | 'deriv' | 'funding'
export type ReviewSub = 'debrief' | 'guide' | 'glossary'

export interface Sim {
  status: Status | null
  rows: ListRow[]
  rowMap: Map<string, ListRow>
  account: Account | null
  workbench: Workbench | null
  conn: boolean
  sym: string
  quote: Quote | null
  ticks: Tick[]
  minute: Minute | null
  orders: OrderRec[]
  fills: FillRec[]
  reg: Regulation | null
  watch: string[]
  toasts: Toast[]
  navOrder: MutableRefObject<string[]>
  theme: ThemeName
  palette: ColorPalette
  nav: PrimaryNav
  portfolioSub: PortfolioSub
  proSub: ProSub
  reviewSub: ReviewSub
  draftPrice: number | null
  draftSide: 'BUY' | 'SELL'
  draftQty: number | null
  roleHallOpen: boolean
  setSym: (s: string) => void
  setTheme: (t: ThemeName) => void
  setPalette: (p: ColorPalette) => void
  setNav: (n: PrimaryNav) => void
  setPortfolioSub: (s: PortfolioSub) => void
  setProSub: (s: ProSub) => void
  setReviewSub: (s: ReviewSub) => void
  openTradeFor: (symbol: string, side?: 'BUY' | 'SELL', price?: number | null, qty?: number | null) => void
  setDraftOrder: (price: number | null, side?: 'BUY' | 'SELL', qty?: number | null) => void
  setRoleHallOpen: (open: boolean) => void
  ctl: (action: string, value?: number | boolean) => Promise<void>
  refreshTrading: () => void
  refreshWorkbench: () => void
  toast: (kind: ToastKind, title: string, text?: string) => void
  dismiss: (id: number) => void
  toggleWatch: (s: string) => void
}

const Ctx = createContext<Sim | null>(null)

export function useSim(): Sim {
  const v = useContext(Ctx)
  if (!v) throw new Error('useSim outside provider')
  return v
}

const LS_WATCH = 'sim.watch.v3'
const LS_SYM = 'sim.sym.v3'
const LS_THEME = 'sim.theme.v3'
const LS_PALETTE = 'sim.palette.v3'

function loadWatch(): string[] | null {
  try {
    const v = JSON.parse(localStorage.getItem(LS_WATCH) || 'null')
    return Array.isArray(v) ? v.filter((x) => typeof x === 'string') : null
  } catch { return null }
}

export function SimProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status | null>(null)
  const [rows, setRows] = useState<ListRow[]>([])
  const [account, setAccount] = useState<Account | null>(null)
  const [workbench, setWorkbench] = useState<Workbench | null>(null)
  const [conn, setConn] = useState(false)
  const [sym, setSymState] = useState<string>(() => localStorage.getItem(LS_SYM) || 'sh600519')
  const [quote, setQuote] = useState<Quote | null>(null)
  const [ticks, setTicks] = useState<Tick[]>([])
  const [minute, setMinute] = useState<Minute | null>(null)
  const [orders, setOrders] = useState<OrderRec[]>([])
  const [fills, setFills] = useState<FillRec[]>([])
  const [reg, setReg] = useState<Regulation | null>(null)
  const [watch, setWatch] = useState<string[]>(() => loadWatch() ?? [])
  const [toasts, setToasts] = useState<Toast[]>([])
  const [theme, setThemeState] = useState<ThemeName>(() => (localStorage.getItem(LS_THEME) === 'ivory' ? 'ivory' : 'obsidian'))
  const [palette, setPaletteState] = useState<ColorPalette>(() => (localStorage.getItem(LS_PALETTE) === 'us' ? 'us' : 'cn'))

  // Clean 2-level navigation (Primary Category -> Sub-Category)
  const [nav, setNav] = useState<PrimaryNav>('portfolio')
  const [portfolioSub, setPortfolioSub] = useState<PortfolioSub>('holdings')
  const [proSub, setProSub] = useState<ProSub>('role')
  const [reviewSub, setReviewSub] = useState<ReviewSub>('debrief')

  const [draftPrice, setDraftPrice] = useState<number | null>(null)
  const [draftSide, setDraftSide] = useState<'BUY' | 'SELL'>('BUY')
  const [draftQty, setDraftQty] = useState<number | null>(null)
  const [roleHallOpen, setRoleHallOpen] = useState(false)

  const sock = useRef<ReturnType<typeof openSocket> | null>(null)
  const symRef = useRef(sym)
  symRef.current = sym
  const dateRef = useRef('')
  const seen = useRef<Set<string> | null>(null)
  const orderState = useRef<Map<number, string>>(new Map())
  const navOrder = useRef<string[]>([])

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    document.documentElement.dataset.palette = palette
    const meta = document.querySelector('meta[name="theme-color"]')
    if (meta) meta.setAttribute('content', theme === 'ivory' ? '#f6f7f9' : '#090c12')
    localStorage.setItem(LS_THEME, theme)
    localStorage.setItem(LS_PALETTE, palette)
    syncChartTheme()
  }, [theme, palette])

  const toast = useCallback((kind: ToastKind, title: string, text?: string) => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t.slice(-3), { id, kind, title, text }])
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === 'error' || kind === 'warn' ? 7500 : 4200)
  }, [])
  const dismiss = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), [])

  const refreshWorkbench = useCallback(() => {
    api.workbench(symRef.current || undefined).then(setWorkbench).catch(() => {})
  }, [])

  const refreshTrading = useCallback(() => {
    Promise.all([api.orders(), api.fills()]).then(([o, f]) => {
      const prev = orderState.current
      const first = prev.size === 0
      for (const r of o) {
        const was = prev.get(r.oid)
        if (!first && was && was !== r.status && r.status === '废单') {
          toast('error', `委托失败：${r.side} ${r.name}`, r.msg || '交易所拒绝该笔委托')
        }
        prev.set(r.oid, r.status)
      }
      setOrders(o)
      setFills(f)
    }).catch(() => {})
    api.account().then(setAccount).catch(() => {})
    refreshWorkbench()
  }, [toast, refreshWorkbench])

  const handleEvents = useCallback((events: UserEvent[]) => {
    const keyOf = (e: any) => (e.type === 'fill' ? `f-${e.oid}-${e.date}-${e.time}-${e.qty}-${e.price}` : e.type === 'regulation' ? `r-${e.id}-${e.date}` : `${e.type}-${JSON.stringify(e)}`)
    if (seen.current === null) {
      seen.current = new Set(events.map(keyOf))
      return
    }
    let hasFill = false
    for (const e of events as any[]) {
      const k = keyOf(e)
      if (seen.current.has(k)) continue
      seen.current.add(k)
      if (e.type === 'fill') {
        hasFill = true
        const buy = e.side === '买入'
        toast(buy ? 'buy' : 'sell', `成交回报 · ${e.side} ${e.name}`, `${e.qty}股 @ ${Number(e.price).toFixed(2)}`)
      } else if (e.type === 'regulation') {
        toast('warn', `监管提示 · ${e.name} ${e.kind}`, `${e.detail}${e.measure ? `。措施：${e.measure}` : ''}`)
        api.regulation().then(setReg).catch(() => {})
      }
    }
    if (hasFill) refreshTrading()
  }, [toast, refreshTrading])

  const loadSymbol = useCallback((s: string) => {
    api.book(s).then((q) => { if (q.symbol === symRef.current) setQuote(q) }).catch(() => {})
    api.ticks(s, 150).then((t) => { if (s === symRef.current) setTicks(t) }).catch(() => {})
    api.minute(s).then((m) => { if (m.symbol === symRef.current) setMinute(m) }).catch(() => {})
    api.workbench(s).then(setWorkbench).catch(() => {})
  }, [])

  useEffect(() => {
    api.stocks().then((r) => {
      setRows(r)
      if (!r.some((x) => x.symbol === symRef.current) && r.length) setSymState(r[0].symbol)
    }).catch(() => {})
    api.status().then((s) => { setStatus(s); dateRef.current = s.date }).catch(() => {})
    api.regulation().then(setReg).catch(() => {})
    refreshTrading()
    sock.current = openSocket((m: Frame) => {
      setStatus(m.status)
      setRows(m.list)
      setAccount(m.account)
      if (m.status.date !== dateRef.current) {
        const fresh = dateRef.current !== ''
        dateRef.current = m.status.date
        if (fresh && symRef.current) {
          setMinute(null)
          setTicks([])
          loadSymbol(symRef.current)
          refreshTrading()
        }
      }
      if (m.quote && m.quote.symbol === symRef.current) {
        setQuote((prev) => (prev && prev.symbol === m.quote.symbol ? { ...prev, ...m.quote } : m.quote))
        setTicks((prev) => mergeTicks(m.ticks, prev))
        setMinute((prev) => mergeMinute(prev, m.minute_tail, m.quote))
      }
      handleEvents(m.events || [])
    }, setConn)
    return () => sock.current?.close()
  }, [])

  useEffect(() => {
    if (!sym) return
    localStorage.setItem(LS_SYM, sym)
    sock.current?.sub(sym)
    setQuote((q) => (q && q.symbol === sym ? q : null))
    setTicks([])
    setMinute((m) => (m && m.symbol === sym ? m : null))
    loadSymbol(sym)
  }, [sym, loadSymbol])

  useEffect(() => {
    const a = window.setInterval(refreshTrading, 2500)
    const b = window.setInterval(() => api.regulation().then(setReg).catch(() => {}), 5000)
    const c = window.setInterval(() => {
      const s = symRef.current
      if (s) api.minute(s).then((m) => { if (m.symbol === symRef.current) setMinute(m) }).catch(() => {})
    }, 20000)
    return () => { clearInterval(a); clearInterval(b); clearInterval(c) }
  }, [refreshTrading])

  const watchInit = useRef(loadWatch() !== null)
  useEffect(() => {
    if (!rows.length) return
    if (!watchInit.current) {
      watchInit.current = true
      setWatch(['sh600519', 'sz300750', 'sh688981', 'bj920799', 'usNVDA', 'usAAPL', 'usTSLA', 'sz002024'].filter((s) => rows.some((r) => r.symbol === s)))
      return
    }
    localStorage.setItem(LS_WATCH, JSON.stringify(watch))
  }, [watch, rows.length])

  const setSym = useCallback((s: string) => {
    setDraftPrice(null)
    setDraftQty(null)
    setSymState(s)
  }, [])

  const setTheme = useCallback((t: ThemeName) => setThemeState(t), [])
  const setPalette = useCallback((p: ColorPalette) => setPaletteState(p), [])

  const setDraftOrder = useCallback((price: number | null, side?: 'BUY' | 'SELL', qty?: number | null) => {
    setDraftPrice(price)
    if (side) setDraftSide(side)
    if (qty !== undefined) setDraftQty(qty)
  }, [])

  const openTradeFor = useCallback((symbol: string, side: 'BUY' | 'SELL' = 'BUY', price: number | null = null, qty: number | null = null) => {
    setSymState(symbol)
    setDraftSide(side)
    setDraftPrice(price)
    setDraftQty(qty)
    setNav('trade')
  }, [])

  const toggleWatch = useCallback((s: string) => setWatch((w) => (w.includes(s) ? w.filter((x) => x !== s) : [...w, s])), [])
  const ctl = useCallback(async (action: string, value?: number | boolean) => {
    try {
      const st = await api.control(action, value)
      setStatus(st)
      if (action === 'next_day' || action === 'run_to_close' || action === 'reset_account') {
        refreshTrading()
        if (symRef.current) loadSymbol(symRef.current)
      }
    } catch (e: any) {
      toast('error', '操作失败', e?.message ?? String(e))
    }
  }, [toast, refreshTrading, loadSymbol])

  const rowMap = useMemo(() => new Map(rows.map((r) => [r.symbol, r])), [rows])
  const q = quote && quote.symbol === sym ? quote : null
  const mn = minute && minute.symbol === sym ? minute : null

  const value: Sim = {
    status, rows, rowMap, account, workbench, conn, sym, quote: q, ticks, minute: mn, orders, fills, reg, watch, toasts, navOrder,
    theme, palette, nav, portfolioSub, proSub, reviewSub, draftPrice, draftSide, draftQty, roleHallOpen,
    setSym, setTheme, setPalette, setNav, setPortfolioSub, setProSub, setReviewSub,
    openTradeFor, setDraftOrder, setRoleHallOpen,
    ctl, refreshTrading, refreshWorkbench, toast, dismiss, toggleWatch,
  }
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const isOpenOrder = (o: OrderRec) => OPEN_STATUS.includes(o.status)

function sameTick(a: Tick, b: Tick) {
  return a.time === b.time && a.price === b.price && a.vol === b.vol && a.dir === b.dir
}

function mergeTicks(fresh: Tick[], prev: Tick[]): Tick[] {
  if (!fresh?.length) return prev
  if (!prev.length) return fresh
  const k = fresh.findIndex((t) => sameTick(t, prev[0]))
  if (k === 0) return prev
  const add = k < 0 ? fresh : fresh.slice(0, k)
  return [...add, ...prev].slice(0, 400)
}

function mergeMinute(prev: Minute | null, tail: MinutePoint[], q: Quote): Minute | null {
  if (!prev || prev.symbol !== q.symbol || !tail?.length) return prev
  const pts = prev.points.slice()
  for (const p of tail) {
    const i = pts.findIndex((x) => x.i === p.i)
    if (i >= 0) pts[i] = p
    else pts.push(p)
  }
  pts.sort((a, b) => a.i - b.i)
  return { ...prev, points: pts, prev_close: q.prev_close, up_limit: q.up_limit, dn_limit: q.dn_limit }
}
