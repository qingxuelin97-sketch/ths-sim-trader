import { alertCond, alertValue } from './alertDefs'
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import type { MutableRefObject, ReactNode } from 'react'
import {
  api, loadLocalWatch, openSocket, OPEN_STATUS, saveLocalWatch, type Board, type Period, type SortKey,
} from './api'
import { syncChartTheme, type ColorPalette } from './components/charts/canvas'
import { TableModel } from './tableModel'
import type {
  Account, Breadth, FillRec, Frame, ListRow, Minute, MinutePoint, OrderRec, Quote, Regulation, Status, Tick, UserEvent, Workbench,
} from './types'

export type ToastKind = 'buy' | 'sell' | 'ok' | 'info' | 'warn' | 'error'
export interface Toast { id: number; kind: ToastKind; title: string; text?: string }

export type Page = 'list' | 'stock'
export type ChartMode = 'min' | 'min5' | Period
/** 个股右侧底部单字标签：笔 价 资 筹 值 公 */
export type InfoTab = 'bi' | 'jia' | 'zi' | 'chou' | 'zhi' | 'gong'
export type TradeTab = 'buy' | 'sell' | 'cancel' | 'funds' | 'orders' | 'fills' | 'hist' | 'other'
export type WinId = 'role' | 'deriv' | 'funding' | 'fund' | 'quant' | 'mm' | 'review' | 'portfolio' | 'shortline' | 'help' | 'lhb' | 'disclose' | 'live' | 'sandbox' | 'radar' | 'hunter' | 'algo' | 'board' | 'research' | 'trainer' | 'alerts'
export interface WinState { id: WinId; tab?: string; z: number; seq: number }

export type MsgIcon = 'info' | 'warn' | 'error' | 'question'
export interface MsgBoxState {
  id: number; title: string; icon: MsgIcon; body: ReactNode
  kind: 'alert' | 'confirm'; yes?: string; no?: string
  resolve: (v: boolean) => void
}

export interface OrderDraft { side: 'BUY' | 'SELL'; price: number | null; qty: number | null; nonce: number }

export const BOARD_CN: Record<Board, string> = {
  watch: '自选股', all: '沪深京A股', sh: '上证A股', sz: '深证A股', cyb: '创业板', kcb: '科创板', bj: '北证A股', st: 'ST板块', hold: '持仓股', us: '美股',
}

export interface Sim {
  // ---- market / account data
  status: Status | null
  account: Account | null
  workbench: Workbench | null
  reg: Regulation | null
  breadth: Breadth | null
  conn: boolean
  orders: OrderRec[]
  fills: FillRec[]
  rowMap: Map<string, ListRow>
  sym: string
  quote: Quote | null
  ticks: Tick[]
  minute: Minute | null
  watch: string[]
  // ---- ui state
  page: Page
  chartMode: ChartMode
  infoTab: InfoTab
  board: Board
  sort: SortKey | ''
  desc: boolean
  selIndex: number
  table: TableModel
  tradeOpen: boolean
  tradeTab: TradeTab
  draft: OrderDraft
  windows: WinState[]
  msg: MsgBoxState | null
  toasts: Toast[]
  palette: ColorPalette
  confirmOrders: boolean
  orderPrefs: OrderPrefs
  spriteSeed: string | null
  chartKeys: MutableRefObject<((key: string) => boolean) | null>
  // ---- actions
  setSym: (s: string) => void
  openStock: (s?: string, mode?: ChartMode) => void
  backToList: () => void
  setChartMode: (m: ChartMode) => void
  setInfoTab: (t: InfoTab) => void
  setBoard: (b: Board) => void
  setSort: (k: SortKey | '', desc: boolean) => void
  setSelIndex: (i: number) => void
  stepStock: (delta: number) => void
  openTrade: (tab: TradeTab, opts?: { symbol?: string; price?: number | null; qty?: number | null }) => void
  setTradeOpen: (v: boolean) => void
  setTradeTab: (t: TradeTab) => void
  fillPrice: (price: number, sideHint: 'BUY' | 'SELL') => void
  openWin: (id: WinId, tab?: string) => void
  closeWin: (id: WinId) => void
  focusWin: (id: WinId) => void
  setWinTab: (id: WinId, tab: string) => void
  alert: (body: ReactNode, opts?: { title?: string; icon?: MsgIcon }) => Promise<boolean>
  confirm: (body: ReactNode, opts?: { title?: string; icon?: MsgIcon; yes?: string; no?: string }) => Promise<boolean>
  toast: (kind: ToastKind, title: string, text?: string) => void
  dismiss: (id: number) => void
  ctl: (action: string, value?: number | boolean) => Promise<void>
  refreshTrading: () => void
  refreshWorkbench: () => void
  refreshReg: () => void
  toggleWatch: (s: string) => void
  addWatch: (s: string) => void
  removeWatch: (s: string) => void
  setPalette: (p: ColorPalette) => void
  setConfirmOrders: (v: boolean) => void
  setOrderPrefs: (p: Partial<OrderPrefs>) => void
  openSprite: (seed: string) => void
  closeSprite: () => void
  /** 兼容旧组件：打开交易面板并填好股票/方向/价格/数量 */
  openTradeFor: (symbol: string, side?: 'BUY' | 'SELL', price?: number | null, qty?: number | null) => void
}

const Ctx = createContext<Sim | null>(null)

export function useSim(): Sim {
  const v = useContext(Ctx)
  if (!v) throw new Error('useSim outside provider')
  return v
}

const LS_SYM = 'sim.sym.v4'
const LS_PALETTE = 'sim.palette.v3'
const LS_UI = 'sim.ui.v4'
const DEFAULT_WATCH = ['sh600519', 'sz300750', 'sh688981', 'bj920799', 'sz000001', 'sz002594', 'sz002024', 'usNVDA', 'usAAPL', 'usTSLA']

/** 下单习惯：默认委托价（对手价/最新价/本方价）、下单后保留数量、双击五档直接下单 */
export type PriceMode = 'opp' | 'last' | 'own'
export interface OrderPrefs { priceMode: PriceMode; keepQty: boolean; dblClick: boolean }
const DEFAULT_ORDER_PREFS: OrderPrefs = { priceMode: 'opp', keepQty: true, dblClick: false }

interface UiSaved { tradeOpen?: boolean; confirmOrders?: boolean; chartMode?: ChartMode; board?: Board; orderPrefs?: Partial<OrderPrefs> }
function loadUi(): UiSaved {
  try { return JSON.parse(localStorage.getItem(LS_UI) || '{}') || {} } catch { return {} }
}

export function SimProvider({ children }: { children: ReactNode }) {
  const saved = useRef(loadUi()).current
  const [status, setStatus] = useState<Status | null>(null)
  const [account, setAccount] = useState<Account | null>(null)
  const [workbench, setWorkbench] = useState<Workbench | null>(null)
  const [reg, setReg] = useState<Regulation | null>(null)
  const [breadth, setBreadth] = useState<Breadth | null>(null)
  const [conn, setConn] = useState(false)
  const [orders, setOrders] = useState<OrderRec[]>([])
  const [fills, setFills] = useState<FillRec[]>([])
  const [sym, setSymState] = useState<string>(() => localStorage.getItem(LS_SYM) || 'sh600519')
  const [quote, setQuote] = useState<Quote | null>(null)
  const [ticks, setTicks] = useState<Tick[]>([])
  const [minute, setMinute] = useState<Minute | null>(null)
  const [watch, setWatch] = useState<string[]>(() => loadLocalWatch() ?? DEFAULT_WATCH)
  const [rowsVer, setRowsVer] = useState(0)

  const [page, setPage] = useState<Page>('list')
  const [chartMode, setChartModeState] = useState<ChartMode>(saved.chartMode === 'min5' || saved.chartMode === 'min' ? saved.chartMode : 'min')
  const [infoTab, setInfoTab] = useState<InfoTab>('bi')
  const [board, setBoardState] = useState<Board>('watch')
  const [sort, setSortState] = useState<SortKey | ''>('')
  const [desc, setDesc] = useState(true)
  const [selIndex, setSelIndexState] = useState(0)
  const [tradeOpen, setTradeOpenState] = useState<boolean>(saved.tradeOpen ?? true)
  const [tradeTab, setTradeTabState] = useState<TradeTab>('buy')
  const [draft, setDraft] = useState<OrderDraft>({ side: 'BUY', price: null, qty: null, nonce: 0 })
  const [windows, setWindows] = useState<WinState[]>([])
  const [msg, setMsg] = useState<MsgBoxState | null>(null)
  const [toasts, setToasts] = useState<Toast[]>([])
  const [palette, setPaletteState] = useState<ColorPalette>(() => (localStorage.getItem(LS_PALETTE) === 'us' ? 'us' : 'cn'))
  const [confirmOrders, setConfirmOrdersState] = useState<boolean>(saved.confirmOrders ?? true)
  const [orderPrefs, setOrderPrefsState] = useState<OrderPrefs>({ ...DEFAULT_ORDER_PREFS, ...(saved.orderPrefs ?? {}) })
  const [spriteSeed, setSpriteSeed] = useState<string | null>(null)

  const sock = useRef<ReturnType<typeof openSocket> | null>(null)
  const symRef = useRef(sym)
  symRef.current = sym
  const dateRef = useRef('')
  const seen = useRef<Set<string> | null>(null)
  const orderState = useRef<Map<number, string>>(new Map())
  const rowMapRef = useRef<Map<string, ListRow>>(new Map())
  const chartKeys = useRef<((key: string) => boolean) | null>(null)
  const watchRef = useRef(watch)
  watchRef.current = watch
  const holdRef = useRef<string[]>([])
  const msgQueue = useRef<MsgBoxState[]>([])
  const zTop = useRef(10)
  const winSeq = useRef(0)
  const breadthFromFrame = useRef(false)

  const table = useMemo(() => new TableModel(() => ({ watch: watchRef.current, hold: holdRef.current })), [])

  // ------------------------------------------------------------------ palette (红涨绿跌 / 绿涨红跌)
  useEffect(() => {
    document.documentElement.dataset.palette = palette
    localStorage.setItem(LS_PALETTE, palette)
    syncChartTheme()
  }, [palette])

  useEffect(() => {
    try { localStorage.setItem(LS_UI, JSON.stringify({ tradeOpen, confirmOrders, chartMode, board, orderPrefs })) } catch { /* ignore */ }
  }, [tradeOpen, confirmOrders, chartMode, board, orderPrefs])

  // ------------------------------------------------------------------ notifications
  const toast = useCallback((kind: ToastKind, title: string, text?: string) => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t.slice(-3), { id, kind, title, text }])
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === 'error' || kind === 'warn' ? 8000 : 4500)
  }, [])
  const dismiss = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), [])

  const pushMsg = useCallback((m: Omit<MsgBoxState, 'id' | 'resolve'>) => new Promise<boolean>((resolve) => {
    const box: MsgBoxState = {
      ...m,
      id: Date.now() + Math.random(),
      resolve: (v: boolean) => {
        resolve(v)
        const next = msgQueue.current.shift() ?? null
        setMsg(next)
      },
    }
    setMsg((cur) => {
      if (cur) { msgQueue.current.push(box); return cur }
      return box
    })
  }), [])

  const alert = useCallback((body: ReactNode, opts?: { title?: string; icon?: MsgIcon }) =>
    pushMsg({ kind: 'alert', title: opts?.title ?? '提示', icon: opts?.icon ?? 'info', body }), [pushMsg])
  const confirm = useCallback((body: ReactNode, opts?: { title?: string; icon?: MsgIcon; yes?: string; no?: string }) =>
    pushMsg({ kind: 'confirm', title: opts?.title ?? '确认', icon: opts?.icon ?? 'question', body, yes: opts?.yes, no: opts?.no }), [pushMsg])

  // ------------------------------------------------------------------ polling helpers
  const refreshWorkbench = useCallback(() => {
    api.workbench(symRef.current || undefined).then(setWorkbench).catch(() => {})
  }, [])
  const refreshReg = useCallback(() => { api.regulation().then(setReg).catch(() => {}) }, [])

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
  }, [toast])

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
        toast(buy ? 'buy' : 'sell', `成交回报：${e.side} ${e.name}`, `成交 ${e.qty} 股，成交价 ${Number(e.price).toFixed(2)}`)
      } else if (e.type === 'regulation') {
        toast('warn', `监管提示：${e.name} ${e.kind}`, `${e.detail}${e.measure ? `。措施：${e.measure}` : ''}`)
        refreshReg()
      } else if (e.type === 'market_alert') {
        toast('warn', `预警：${e.name ?? e.symbol} ${alertCond(e.metric, e.threshold)}`,
          `${e.time} 触发，当前 ${alertValue(e.metric, e.observed)}${e.occurrence > 1 ? `（第 ${e.occurrence} 次）` : ''}`)
      }
    }
    if (hasFill) { refreshTrading(); refreshWorkbench() }
  }, [toast, refreshTrading, refreshWorkbench, refreshReg])

  const loadSymbol = useCallback((s: string) => {
    api.book(s).then((q) => { if (q.symbol === symRef.current) setQuote(q) }).catch(() => {})
    api.ticks(s, 200).then((t) => { if (s === symRef.current) setTicks(t) }).catch(() => {})
    api.minute(s).then((m) => { if (m.symbol === symRef.current) setMinute(m) }).catch(() => {})
  }, [])

  // ------------------------------------------------------------------ boot + websocket
  useEffect(() => {
    api.status().then((s) => { setStatus(s); dateRef.current = s.date }).catch(() => {})
    refreshReg()
    refreshTrading()
    refreshWorkbench()
    api.breadth().then(setBreadth).catch(() => {})
    // 自选股：服务端（/api/watchlist）可用时以服务端为准；不可用（静态包/旧后端）才用本地存储
    api.watchlistGet().then((srv) => {
      if (srv === null) return
      setWatch(srv)
      table.invalidate()
    })
    sock.current = openSocket((m: Frame) => {
      setStatus(m.status)
      if (m.account) setAccount(m.account)
      if (m.breadth) { breadthFromFrame.current = true; setBreadth(m.breadth) }
      if (m.list && m.list.length) {
        const map = rowMapRef.current
        for (const r of m.list) map.set(r.symbol, r)
        setRowsVer((v) => (v + 1) % 1e9)
      }
      if (m.status.date !== dateRef.current) {
        const fresh = dateRef.current !== ''
        dateRef.current = m.status.date
        if (fresh && symRef.current) {
          setMinute(null)
          setTicks([])
          loadSymbol(symRef.current)
          refreshTrading()
          table.invalidate()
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

  // 选中股票变化：立即订阅 + 去抖后加载（列表里快速上下移动时不至于打爆后端）
  useEffect(() => {
    if (!sym) return
    localStorage.setItem(LS_SYM, sym)
    sock.current?.sub(sym)
    setQuote((q) => (q && q.symbol === sym ? q : null))
    setTicks([])
    setMinute((m) => (m && m.symbol === sym ? m : null))
    const id = window.setTimeout(() => {
      api.focus(sym).then((q) => { if (q && q.symbol === symRef.current && q.bids) setQuote((p) => (p && p.symbol === q.symbol ? { ...p, ...q } : q)) })
      loadSymbol(sym)
      refreshWorkbench()
    }, 180)
    return () => clearTimeout(id)
  }, [sym, loadSymbol, refreshWorkbench])

  useEffect(() => {
    const a = window.setInterval(refreshTrading, 2500)
    const b = window.setInterval(refreshReg, 5000)
    const c = window.setInterval(() => {
      const s = symRef.current
      if (s) api.minute(s).then((m) => { if (m.symbol === symRef.current) setMinute(m) }).catch(() => {})
    }, 20000)
    const d = window.setInterval(refreshWorkbench, 5000)
    const e = window.setInterval(() => {
      if (!breadthFromFrame.current) api.breadth().then(setBreadth).catch(() => {})
    }, 3000)
    return () => { clearInterval(a); clearInterval(b); clearInterval(c); clearInterval(d); clearInterval(e) }
  }, [refreshTrading, refreshReg, refreshWorkbench])

  // 持仓股变化 → 持仓板块刷新
  const holdKey = (account?.positions || []).filter((p) => p.total > 0).map((p) => p.symbol).sort().join(',')
  useEffect(() => {
    holdRef.current = holdKey ? holdKey.split(',') : []
    if (table.board === 'hold') table.invalidate()
  }, [holdKey, table])

  // 自选股持久化 + 自选板块刷新
  const watchKey = watch.join(',')
  useEffect(() => {
    saveLocalWatch(watch)
    if (table.board === 'watch') table.invalidate()
  }, [watchKey, table])

  // ------------------------------------------------------------------ navigation
  const setSym = useCallback((s: string) => {
    if (!s || s === symRef.current) return
    symRef.current = s
    setDraft((d) => ({ ...d, price: null, qty: null, nonce: d.nonce + 1 }))
    setSymState(s)
  }, [])

  const setChartMode = useCallback((m: ChartMode) => setChartModeState(m), [])

  const openStock = useCallback((s?: string, mode?: ChartMode) => {
    if (s) setSym(s)
    if (mode) setChartModeState(mode)
    setPage('stock')
  }, [setSym])

  const backToList = useCallback(() => setPage('list'), [])

  const applyQuery = useCallback((b: Board, k: SortKey | '', d: boolean) => {
    table.setQuery(b, k, d)
    setBoardState(b)
    setSortState(k)
    setDesc(d)
  }, [table])

  const setBoard = useCallback((b: Board) => {
    applyQuery(b, b === 'watch' || b === 'hold' ? '' : table.sort, table.desc)
    setSelIndexState(0)
    setPage('list')
  }, [applyQuery, table])

  const setSort = useCallback((k: SortKey | '', d: boolean) => {
    applyQuery(table.board, k, d)
    setSelIndexState(0)
  }, [applyQuery, table])

  // 首次进入：table 默认 = 自选股
  useEffect(() => { table.setQuery(board, sort, desc) }, [])

  const setSelIndex = useCallback((i: number) => {
    const total = table.total
    const n = Math.max(0, total > 0 ? Math.min(total - 1, i) : 0)
    setSelIndexState(n)
    const r = table.row(n)
    if (r) setSym(r.symbol)
    else table.fetchRow(n).then((row) => { if (row) setSym(row.symbol) })
  }, [table, setSym])

  const stepStock = useCallback((delta: number) => {
    const cur = table.indexOf(symRef.current)
    const base = cur >= 0 ? cur : selIndex
    const total = table.total
    if (total <= 0) return
    let n = base + delta
    if (n < 0) n = total - 1
    if (n >= total) n = 0
    setSelIndexState(n)
    table.fetchRow(n).then((row) => { if (row) setSym(row.symbol) })
  }, [table, selIndex, setSym])

  // ------------------------------------------------------------------ trade panel
  const setTradeOpen = useCallback((v: boolean) => setTradeOpenState(v), [])
  const setTradeTab = useCallback((t: TradeTab) => setTradeTabState(t), [])
  const openTrade = useCallback((tab: TradeTab, opts?: { symbol?: string; price?: number | null; qty?: number | null }) => {
    setTradeOpenState(true)
    setTradeTabState(tab)
    if (opts?.symbol) setSym(opts.symbol)
    if (tab === 'buy' || tab === 'sell') {
      const side = tab === 'buy' ? 'BUY' : 'SELL'
      setDraft((d) => ({
        side,
        price: opts && 'price' in opts ? opts.price ?? null : null,
        qty: opts && 'qty' in opts ? opts.qty ?? null : null,
        nonce: d.nonce + 1,
      }))
    }
  }, [setSym])
  const tradeTabRef = useRef(tradeTab)
  tradeTabRef.current = tradeTab
  const tradeOpenRef = useRef(tradeOpen)
  tradeOpenRef.current = tradeOpen
  const fillPrice = useCallback((price: number, sideHint: 'BUY' | 'SELL') => {
    const t = tradeTabRef.current
    if (tradeOpenRef.current && (t === 'buy' || t === 'sell')) {
      setDraft((d) => ({ side: t === 'buy' ? 'BUY' : 'SELL', price, qty: null, nonce: d.nonce + 1 }))
    } else {
      setTradeOpenState(true)
      setTradeTabState(sideHint === 'BUY' ? 'buy' : 'sell')
      setDraft((d) => ({ side: sideHint, price, qty: null, nonce: d.nonce + 1 }))
    }
  }, [])
  const openTradeFor = useCallback((symbol: string, side: 'BUY' | 'SELL' = 'BUY', price: number | null = null, qty: number | null = null) => {
    openTrade(side === 'BUY' ? 'buy' : 'sell', { symbol, price, qty })
  }, [openTrade])

  // ------------------------------------------------------------------ windows
  const openWin = useCallback((id: WinId, tab?: string) => {
    zTop.current += 1
    const z = zTop.current
    setWindows((ws) => {
      const cur = ws.find((w) => w.id === id)
      if (cur) return ws.map((w) => (w.id === id ? { ...w, z, tab: tab ?? w.tab } : w))
      winSeq.current += 1
      return [...ws, { id, tab, z, seq: winSeq.current }]
    })
    if (id === 'review' || id === 'shortline') refreshReg()
    refreshWorkbench()
  }, [refreshReg, refreshWorkbench])
  const closeWin = useCallback((id: WinId) => setWindows((ws) => ws.filter((w) => w.id !== id)), [])
  const focusWin = useCallback((id: WinId) => {
    setWindows((ws) => {
      const top = Math.max(0, ...ws.map((w) => w.z))
      const cur = ws.find((w) => w.id === id)
      if (!cur || cur.z === top) return ws
      zTop.current += 1
      const z = zTop.current
      return ws.map((w) => (w.id === id ? { ...w, z } : w))
    })
  }, [])
  const setWinTab = useCallback((id: WinId, tab: string) => setWindows((ws) => ws.map((w) => (w.id === id ? { ...w, tab } : w))), [])

  // ------------------------------------------------------------------ watchlist
  const editWatch = useCallback((s: string, action: 'add' | 'remove') => {
    setWatch((w) => (action === 'add' ? (w.includes(s) ? w : [...w, s]) : w.filter((x) => x !== s)))
    api.watchlistEdit(s, action).then((srv) => {
      if (!srv) return
      setWatch(srv)
      if (table.board === 'watch') table.invalidate()      // 服务端已生效后再刷新自选板块
    })
  }, [table])
  const addWatch = useCallback((s: string) => editWatch(s, 'add'), [editWatch])
  const removeWatch = useCallback((s: string) => editWatch(s, 'remove'), [editWatch])
  const toggleWatch = useCallback((s: string) => editWatch(s, watchRef.current.includes(s) ? 'remove' : 'add'), [editWatch])

  // ------------------------------------------------------------------ simulation control
  const ctl = useCallback(async (action: string, value?: number | boolean) => {
    try {
      const st = await api.control(action, value)
      setStatus(st)
      if (action === 'next_day' || action === 'run_to_close' || action === 'reset_account' || action === 'jump_open') {
        refreshTrading()
        refreshWorkbench()
        refreshReg()
        table.invalidate()
        if (symRef.current) loadSymbol(symRef.current)
      }
    } catch (e: any) {
      alert(e?.message ?? String(e), { title: '操作失败', icon: 'error' })
    }
  }, [alert, refreshTrading, refreshWorkbench, refreshReg, loadSymbol, table])

  const setPalette = useCallback((p: ColorPalette) => setPaletteState(p), [])
  const setConfirmOrders = useCallback((v: boolean) => setConfirmOrdersState(v), [])
  const setOrderPrefs = useCallback((p: Partial<OrderPrefs>) => setOrderPrefsState((o) => ({ ...o, ...p })), [])
  const openSprite = useCallback((seed: string) => setSpriteSeed(seed), [])
  const closeSprite = useCallback(() => setSpriteSeed(null), [])

  const rowMap = useMemo(() => new Map(rowMapRef.current), [rowsVer])
  const q = quote && quote.symbol === sym ? quote : null
  const mn = minute && minute.symbol === sym ? minute : null

  const value: Sim = {
    status, account, workbench, reg, breadth, conn, orders, fills, rowMap, sym, quote: q, ticks, minute: mn, watch,
    page, chartMode, infoTab, board, sort, desc, selIndex, table, tradeOpen, tradeTab, draft, windows, msg, toasts,
    palette, confirmOrders, orderPrefs, spriteSeed, chartKeys,
    setSym, openStock, backToList, setChartMode, setInfoTab, setBoard, setSort, setSelIndex, stepStock,
    openTrade, setTradeOpen, setTradeTab, fillPrice, openWin, closeWin, focusWin, setWinTab,
    alert, confirm, toast, dismiss, ctl, refreshTrading, refreshWorkbench, refreshReg,
    toggleWatch, addWatch, removeWatch, setPalette, setConfirmOrders, setOrderPrefs, openSprite, closeSprite, openTradeFor,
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
  return [...add, ...prev].slice(0, 1000)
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
