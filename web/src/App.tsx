import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, fmt, openSocket } from './api'
import type { Account, Bar, FillRec, Flow, ListRow, Minute, NewsItem, OrderRec, Quote, Regulation, Status, Tick } from './types'
import { IntradayChart, KlineChart } from './components/charts'
import { QuotePanel } from './components/QuotePanel'
import { QuoteList, Watchlist } from './components/Lists'
import { TradePanel } from './components/TradePanel'
import { CounterpartyPanel, FlowPanel, NewsPanel, RegulationPanel } from './components/Panels'

type View = 'list' | 'stock'
type ChartMode = 'min' | 'k' | 'flow' | 'cp' | 'reg' | 'news'

export default function App() {
  const [status, setStatus] = useState<Status | null>(null)
  const [rows, setRows] = useState<ListRow[]>([])
  const [sym, setSym] = useState('')
  const [view, setView] = useState<View>('stock')
  const [mode, setMode] = useState<ChartMode>('min')
  const [quote, setQuote] = useState<Quote | null>(null)
  const [ticks, setTicks] = useState<Tick[]>([])
  const [minute, setMinute] = useState<Minute | null>(null)
  const [bars, setBars] = useState<Bar[]>([])
  const [account, setAccount] = useState<Account | null>(null)
  const [orders, setOrders] = useState<OrderRec[]>([])
  const [fills, setFills] = useState<FillRec[]>([])
  const [reg, setReg] = useState<Regulation | null>(null)
  const [flow, setFlow] = useState<Flow | null>(null)
  const [news, setNews] = useState<NewsItem[]>([])
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY')
  const [tab, setTab] = useState('pos')
  const [collapsed, setCollapsed] = useState(false)
  const [l2, setL2] = useState(false)
  const [pick, setPick] = useState<{ price: number; n: number } | null>(null)
  const [conn, setConn] = useState(false)
  const [spirit, setSpirit] = useState<string | null>(null)
  const [spiritIx, setSpiritIx] = useState(0)
  const [toasts, setToasts] = useState<{ id: number; text: string; kind: string }[]>([])
  const sock = useRef<ReturnType<typeof openSocket> | null>(null)
  const seenEvents = useRef<Set<string>>(new Set())
  const symRef = useRef(sym)
  symRef.current = sym

  const toast = useCallback((text: string, kind = 'info') => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t.slice(-4), { id, text, kind }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 7000)
  }, [])

  const refreshTrading = useCallback(async () => {
    try {
      const [a, o, f] = await Promise.all([api.account(), api.orders(), api.fills()])
      setAccount(a); setOrders(o); setFills(f)
    } catch { /* ignore */ }
  }, [])

  // bootstrap + websocket
  useEffect(() => {
    api.stocks().then((r) => { setRows(r); if (r.length) setSym((s) => s || r[0].symbol) })
    api.status().then(setStatus)
    refreshTrading()
    sock.current = openSocket((m) => {
      if (m.type !== 'frame') return
      setStatus(m.status)
      setRows(m.list)
      setAccount(m.account)
      if (m.quote && m.quote.symbol === symRef.current) {
        setQuote((prev) => ({ ...m.quote, bid_queue: prev?.bid_queue, ask_queue: prev?.ask_queue }))
        setTicks((prev) => mergeTicks(m.ticks, prev))
        setMinute((prev) => mergeMinute(prev, m.minute_tail, m.quote))
      }
      for (const e of m.events as any[]) {
        const key = `${e.type}-${e.oid ?? e.id}-${e.time}-${e.qty ?? ''}`
        if (seenEvents.current.has(key)) continue
        seenEvents.current.add(key)
        if (e.type === 'fill') toast(`成交回报：${e.side} ${e.name} ${e.qty}股 @ ${e.price.toFixed(2)}`)
        if (e.type === 'regulation') toast(`【交易所监管】${e.name} ${e.kind}：${e.detail}。措施：${e.measure}`, 'warn')
      }
    }, setConn)
    return () => sock.current?.close()
  }, [])

  // symbol change
  useEffect(() => {
    if (!sym) return
    sock.current?.sub(sym)
    api.book(sym).then(setQuote)
    api.ticks(sym, 150).then(setTicks)
    api.minute(sym).then(setMinute)
    api.kline(sym).then(setBars)
    api.flow(sym).then(setFlow)
  }, [sym])

  // periodic refresh of slower panels
  useEffect(() => {
    const id = setInterval(() => {
      if (!symRef.current) return
      refreshTrading()
      api.regulation().then(setReg).catch(() => {})
      if (mode === 'flow' || mode === 'cp') api.flow(symRef.current).then(setFlow).catch(() => {})
      if (mode === 'k') api.kline(symRef.current).then(setBars).catch(() => {})
      if (mode === 'news') api.news().then(setNews).catch(() => {})
      if (l2) api.book(symRef.current).then((b) => setQuote((q) => (q && q.symbol === b.symbol ? { ...q, bid_queue: b.bid_queue, ask_queue: b.ask_queue } : q))).catch(() => {})
      if (Math.random() < 0.1) api.minute(symRef.current).then(setMinute).catch(() => {})
    }, 2000)
    return () => clearInterval(id)
  }, [mode, l2])

  useEffect(() => { if (mode === 'news') api.news().then(setNews); if (mode === 'reg') api.regulation().then(setReg) }, [mode])

  const idx = rows.findIndex((r) => r.symbol === sym)
  const spiritList = useMemo(() => {
    if (spirit === null) return []
    const k = spirit.trim().toLowerCase()
    return rows.filter((r) => !k || r.code.includes(k) || r.name.includes(k) || r.symbol.includes(k)).slice(0, 8)
  }, [spirit, rows])

  // keyboard (THS shortcuts)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName
      const typing = tag === 'INPUT' || tag === 'SELECT'
      if (spirit !== null) {
        if (e.key === 'Escape') { setSpirit(null); return }
        if (e.key === 'ArrowDown') { setSpiritIx((i) => Math.min(spiritList.length - 1, i + 1)); e.preventDefault(); return }
        if (e.key === 'ArrowUp') { setSpiritIx((i) => Math.max(0, i - 1)); e.preventDefault(); return }
        if (e.key === 'Enter') { const r = spiritList[spiritIx]; if (r) { setSym(r.symbol); setView('stock') } setSpirit(null); return }
        return
      }
      if (e.key === 'F1') { e.preventDefault(); setSide('BUY'); setCollapsed(false) }
      else if (e.key === 'F2') { e.preventDefault(); setSide('SELL'); setCollapsed(false) }
      else if (e.key === 'F3') { e.preventDefault(); setTab('open'); setCollapsed(false) }
      else if (e.key === 'F5') { e.preventDefault(); setView('stock'); setMode((m) => (m === 'min' ? 'k' : 'min')) }
      else if (e.key === 'F6') { e.preventDefault(); setView('list') }
      else if (e.key === 'F10') { e.preventDefault(); setMode('flow') }
      else if (e.key === 'F12') { e.preventDefault(); setCollapsed((c) => !c) }
      else if (typing) return
      else if ((e.key === 'ArrowDown' || e.key === 'PageDown') && rows.length) { e.preventDefault(); setSym(rows[(idx + 1) % rows.length].symbol) }
      else if ((e.key === 'ArrowUp' || e.key === 'PageUp') && rows.length) { e.preventDefault(); setSym(rows[(idx - 1 + rows.length) % rows.length].symbol) }
      else if (e.key === 'Enter' && view === 'list') setView('stock')
      else if (e.key === 'Escape') setView('list')
      else if (/^[0-9a-zA-Z]$/.test(e.key)) { setSpirit(e.key); setSpiritIx(0) }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [rows, idx, spirit, spiritList, spiritIx, view])

  const ctl = async (a: string, v?: number) => { try { setStatus(await api.control(a, v)) } catch (e: any) { toast(e.message, 'warn') } }
  const q = quote && quote.symbol === sym ? quote : null
  const auctionText = q?.auction ? `集合竞价  虚拟成交价 ${fmt.p(q.auction.price)}  匹配量 ${q.auction.vol}手  未匹配量 ${q.auction.imbalance}手` : q?.suspended ? '停牌核查中' : null

  return (
    <div className="app">
      <div className="menubar">
        <span className="logo">THS-Sim</span>
        {['系统', '功能', '报价', '分析', '扩展行情', '委托', '智能', '工具', '资讯', '帮助'].map((m) => <span key={m} className="m">{m}</span>)}
        <div className="right"><span>模拟盘 · 虚拟资金</span></div>
      </div>
      <div className="toolbar">
        <div className={`tb ${view === 'list' ? 'on' : ''}`} onClick={() => setView('list')}>沪深京A(F6)</div>
        <div className={`tb ${view === 'stock' && mode === 'min' ? 'on' : ''}`} onClick={() => { setView('stock'); setMode('min') }}>分时(F5)</div>
        <div className={`tb ${view === 'stock' && mode === 'k' ? 'on' : ''}`} onClick={() => { setView('stock'); setMode('k') }}>日K线</div>
        <div className={`tb ${l2 ? 'on' : ''}`} onClick={() => setL2(!l2)}>Level-2 十档</div>
        <div className={`tb ${mode === 'flow' ? 'on' : ''}`} onClick={() => { setView('stock'); setMode('flow') }}>资金流向</div>
        <div className={`tb ${mode === 'cp' ? 'on' : ''}`} onClick={() => { setView('stock'); setMode('cp') }}>对手盘透视</div>
        <div className={`tb ${mode === 'reg' ? 'on' : ''}`} onClick={() => { setView('stock'); setMode('reg') }}>监管中心{reg && reg.user.level >= 0 ? ' ⚠' : ''}</div>
        <div className={`tb ${mode === 'news' ? 'on' : ''}`} onClick={() => { setView('stock'); setMode('news') }}>短线精灵/资讯</div>
        <div className="spacer" />
        <div className="clock">
          <span className="num">{status ? `${status.date} 第${status.day_index + 1}个模拟交易日` : ''}</span>
          <span>{status?.phase_cn}</span><b className="num">{status?.time}</b>
          <span className="speed">
            <button className={status?.paused ? 'on' : ''} onClick={() => ctl(status?.paused ? 'resume' : 'pause')}>{status?.paused ? '继续' : '暂停'}</button>
            {[1, 2, 5, 10, 20].map((s) => <button key={s} className={status && !status.paused && status.speed === s ? 'on' : ''} onClick={() => { ctl('speed', s); if (status?.paused) ctl('resume') }}>{s}x</button>)}
            <button onClick={() => ctl('run_to_close')}>到收盘</button>
            <button onClick={() => ctl('next_day')}>下一交易日</button>
          </span>
        </div>
      </div>
      <div className={`main ${view === 'list' ? 'listmode' : ''}`}>
        {view === 'list' ? (
          <QuoteList rows={rows} active={sym} onPick={setSym} onOpen={(s) => { setSym(s); setView('stock'); setMode('min') }} />
        ) : (
          <>
            <Watchlist rows={rows} active={sym} onPick={setSym} />
            <div className="center">
              <div className="chart-title num">
                <span className="nm">{q?.name}({q?.code})</span>
                <span className={`tab ${mode === 'min' ? 'on' : ''}`} onClick={() => setMode('min')}>分时</span>
                <span className={`tab ${mode === 'k' ? 'on' : ''}`} onClick={() => setMode('k')}>日K</span>
                {q && mode === 'min' && <>
                  <span><span className="label">最新 </span><span className={fmt.cls(q.price, q.prev_close)}>{fmt.p(q.price)}</span></span>
                  <span><span className="label">均价 </span><span className="yellow">{q.avg_price.toFixed(2)}</span></span>
                  <span><span className="label">涨幅 </span><span className={fmt.cls(q.price, q.prev_close)}>{fmt.pct(q.pct)}</span></span>
                  <span><span className="label">成交量 </span><span className="yellow">{fmt.vol(q.volume)}手</span></span>
                  {q.sealed_up && <span className="up">封涨停</span>}{q.sealed_dn && <span className="down">封跌停</span>}
                  {q.opened_board > 0 && <span className="dim">炸板{q.opened_board}次</span>}
                </>}
              </div>
              <div className="chart-wrap">
                {mode === 'min' && <IntradayChart data={minute && minute.symbol === sym ? minute : null} auction={auctionText} />}
                {mode === 'k' && <KlineChart bars={bars} />}
                {mode === 'flow' && <FlowPanel flow={flow} />}
                {mode === 'cp' && <CounterpartyPanel flow={flow} />}
                {mode === 'reg' && <RegulationPanel reg={reg} />}
                {mode === 'news' && <NewsPanel news={news} alerts={reg?.alerts ?? []} onPick={(s) => { setSym(s); setMode('min') }} />}
              </div>
            </div>
            <QuotePanel q={q} ticks={ticks} l2={l2} onPick={(price, s) => { setSide(s); setPick({ price, n: Date.now() }); setCollapsed(false) }} />
          </>
        )}
      </div>
      <TradePanel q={q} account={account} orders={orders} fills={fills} reg={reg} side={side} setSide={setSide}
        tab={tab} setTab={setTab} pickPrice={pick} onDone={refreshTrading} collapsed={collapsed} setCollapsed={setCollapsed}
        onPickSymbol={(s) => { setSym(s); setView('stock') }} />
      <div className="statusbar num">
        {status?.indices.map((i) => (
          <span key={i.symbol} className="ix"><span className="n">{i.name}</span>
            <span className={fmt.cls(i.last, i.prev_close)}>{i.last.toFixed(2)} {i.change >= 0 ? '+' : ''}{i.change.toFixed(2)} {fmt.pct(i.pct)}</span></span>
        ))}
        <span className={`conn ${conn ? 'ok' : ''}`}>{conn ? '● 行情连接正常' : '○ 正在连接…'}</span>
      </div>
      {spirit !== null && (
        <div className="spirit">
          <div className="t">键盘精灵</div>
          <input autoFocus value={spirit} onChange={(e) => { setSpirit(e.target.value); setSpiritIx(0) }} />
          {spiritList.map((r, i) => (
            <div key={r.symbol} className={`it ${i === spiritIx ? 'on' : ''}`} onClick={() => { setSym(r.symbol); setView('stock'); setSpirit(null) }}>
              <span className="num">{r.code}</span><span>{r.name}</span><span className="dim">{r.board_cn}</span>
            </div>
          ))}
        </div>
      )}
      <div className="toast-wrap">
        {toasts.map((t) => <div key={t.id} className={`toast ${t.kind === 'warn' ? '' : 'info'}`}>{t.text}</div>)}
      </div>
    </div>
  )
}

function mergeTicks(fresh: Tick[], prev: Tick[]): Tick[] {
  if (!prev.length) return fresh
  const top = prev[0]
  const k = fresh.findIndex((t) => t.time === top.time && t.price === top.price && t.vol === top.vol)
  const add = k < 0 ? fresh : fresh.slice(0, k)
  return [...add, ...prev].slice(0, 300)
}

function mergeMinute(prev: Minute | null, tail: any[], q: Quote): Minute | null {
  if (!prev || prev.symbol !== q.symbol) return prev
  const pts = prev.points.slice()
  for (const p of tail) {
    const i = pts.findIndex((x) => x.i === p.i)
    if (i >= 0) pts[i] = p
    else pts.push(p)
  }
  pts.sort((a, b) => a.i - b.i)
  return { ...prev, points: pts, prev_close: q.prev_close, up_limit: q.up_limit, dn_limit: q.dn_limit }
}
