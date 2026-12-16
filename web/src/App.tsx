import { useEffect, useRef, useState } from 'react'
import { useMedia } from './hooks'
import { SimProvider, useSim } from './store'
import { SimBar } from './components/SimBar'
import { Spirit, TabBar, Toasts } from './components/Chrome'
import type { TabKey } from './components/Chrome'
import { HomePage } from './pages/Home'
import { MarketPage, WatchPage } from './pages/Lists'
import { NewsPage } from './pages/News'
import { StockPage } from './pages/Stock'
import { TradePage } from './pages/Trade'
import type { Nav, NewsTab, TradeTab } from './pages/nav'

export default function App() {
  return (
    <SimProvider>
      <Shell />
    </SimProvider>
  )
}

type Pushed = 'stock' | 'trade'
type LeftTab = Exclude<TabKey, 'trade'>

function Shell() {
  const wide = useMedia('(min-width: 1100px)')
  const sim = useSim()
  const [tab, setTab] = useState<TabKey>('home')
  const [left, setLeft] = useState<LeftTab>('watch')
  const [stack, setStack] = useState<Pushed[]>([])
  const [tradeTab, setTradeTab] = useState<TradeTab>('buy')
  const [prefill, setPrefill] = useState<{ price?: number; n: number } | null>(null)
  const [newsSub, setNewsSub] = useState<NewsTab>('news')
  const [spirit, setSpirit] = useState<string | null>(null)
  const [chartReq, setChartReq] = useState<{ tab: string; n: number } | null>(null)
  const top = stack[stack.length - 1]

  const nav: Nav = {
    wide,
    openStock: (s) => {
      sim.setSym(s)
      if (!wide) setStack((st) => (st.includes('stock') ? st.slice(0, st.indexOf('stock') + 1) : [...st, 'stock']))
    },
    openTrade: (t, s, price) => {
      if (s) sim.setSym(s)
      setTradeTab(t)
      setPrefill({ price, n: Date.now() })
      if (!wide) {
        const onTradeTab = tab === 'trade' && stack.length === 0
        if (!onTradeTab) setStack((st) => (st[st.length - 1] === 'trade' ? st : [...st, 'trade']))
      }
    },
    openSearch: (init = '') => setSpirit(init),
    tab: (t, sub) => {
      if (sub) setNewsSub(sub)
      if (wide) { if (t !== 'trade') setLeft(t) } else { setTab(t); setStack([]) }
    },
    back: () => setStack((st) => st.slice(0, -1)),
  }
  const navRef = useRef(nav)
  navRef.current = nav

  // keyboard: letters/digits → 键盘精灵, ↑/↓ change stock, Enter opens, Esc closes, F-keys like the PC client
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (spirit !== null) return
      const el = e.target as HTMLElement | null
      const typing = !!el && (el.tagName === 'INPUT' || el.tagName === 'SELECT' || el.tagName === 'TEXTAREA' || el.isContentEditable)
      const n = navRef.current
      const fkeys: Record<string, () => void> = {
        F1: () => n.openTrade('buy'),
        F2: () => n.openTrade('sell'),
        F3: () => n.openTrade('cancel'),
        F4: () => n.openTrade('query'),
        F5: () => { if (!n.wide && !stack.includes('stock')) n.openStock(sim.sym); setChartReq({ tab: 'toggle', n: Date.now() }) },
        F6: () => n.tab('market'),
        F10: () => { if (!n.wide && !stack.includes('stock')) n.openStock(sim.sym); setChartReq({ tab: 'flow', n: Date.now() }) },
        F12: () => n.openTrade('pos'),
      }
      if (fkeys[e.key]) { e.preventDefault(); fkeys[e.key](); return }
      if (typing || e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'PageDown' || e.key === 'PageUp') {
        const order = sim.navOrder.current.length ? sim.navOrder.current : sim.rows.map((r) => r.symbol)
        if (!order.length) return
        e.preventDefault()
        const i = order.indexOf(sim.sym)
        const d = e.key === 'ArrowDown' || e.key === 'PageDown' ? 1 : -1
        sim.setSym(order[i < 0 ? 0 : (i + d + order.length) % order.length])
        return
      }
      if (e.key === 'Enter') { if (el?.tagName !== 'BUTTON' && sim.sym) n.openStock(sim.sym); return }
      if (e.key === 'Escape') { if (stack.length) n.back(); return }
      if (/^[0-9a-zA-Z]$/.test(e.key)) { e.preventDefault(); setSpirit(e.key) }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [spirit, stack, sim.sym, sim.rows, sim.navOrder])

  const spiritEl = spirit !== null && (
    <Spirit init={spirit} full={!wide} onClose={() => setSpirit(null)} onPick={(s) => { setSpirit(null); nav.openStock(s) }} />
  )

  if (wide) {
    return (
      <div className="app wide">
        <SimBar wide />
        <main className="cols">
          <div className="col col-list">
            {left === 'home' && <HomePage nav={nav} />}
            {left === 'market' && <MarketPage nav={nav} active />}
            {left === 'watch' && <WatchPage nav={nav} active />}
            {left === 'news' && <NewsPage nav={nav} sub={newsSub} setSub={setNewsSub} />}
            <TabBar tab={left} onTab={(t) => nav.tab(t)} without={['trade']} />
          </div>
          <div className="col col-stock"><StockPage nav={nav} chartReq={chartReq} /></div>
          <div className="col col-trade">
            <TradePage nav={nav} tab={tradeTab} setTab={setTradeTab} prefill={prefill} pushed={false} />
          </div>
        </main>
        <Toasts />
        {spiritEl}
      </div>
    )
  }

  return (
    <div className="app narrow">
      <SimBar wide={false} />
      <div className="screen">
        <div className="layer" hidden={stack.length > 0}>
          {tab === 'home' && <HomePage nav={nav} />}
          {tab === 'market' && <MarketPage nav={nav} active={stack.length === 0} />}
          {tab === 'watch' && <WatchPage nav={nav} active={stack.length === 0} />}
          {tab === 'trade' && <TradePage nav={nav} tab={tradeTab} setTab={setTradeTab} prefill={prefill} pushed={false} />}
          {tab === 'news' && <NewsPage nav={nav} sub={newsSub} setSub={setNewsSub} />}
        </div>
        {stack.includes('stock') && (
          <div className="layer pushed" hidden={top !== 'stock'}><StockPage nav={nav} chartReq={chartReq} /></div>
        )}
        {top === 'trade' && (
          <div className="layer pushed"><TradePage nav={nav} tab={tradeTab} setTab={setTradeTab} prefill={prefill} pushed /></div>
        )}
      </div>
      {stack.length === 0 && <TabBar tab={tab} onTab={(t) => nav.tab(t)} />}
      <Toasts />
      {spiritEl}
    </div>
  )
}
