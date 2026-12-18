import { useEffect, useRef, useState } from 'react'
import { KeySprite } from './shell/KeySprite'
import { MenuBar } from './shell/MenuBar'
import { MsgBoxHost, ToastHost } from './shell/Dialogs'
import { StatusBar } from './shell/StatusBar'
import { Toolbar } from './shell/Toolbar'
import { WinHost } from './shell/WinHost'
import { SimProvider, useSim, type Sim } from './store'
import { QuoteTable, rowHeight } from './views/QuoteTable'
import { StockPage } from './views/StockPage'
import { TradePanel } from './views/TradePanel'
import { workerBridge, type BootState } from './workerClient'
import { Terminal } from './terminal/Terminal'
import { syncChartTheme } from './components/charts/canvas'

const isTyping = (el: EventTarget | null) => {
  const t = el as HTMLElement | null
  return !!t && (t.tagName === 'INPUT' || t.tagName === 'SELECT' || t.tagName === 'TEXTAREA' || t.isContentEditable)
}

/** 全局快捷键（同花顺习惯） */
function useHotkeys(s: Sim) {
  const ref = useRef(s)
  ref.current = s
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const S = ref.current
      if (e.defaultPrevented || S.msg) return
      const k = e.key
      const typing = isTyping(e.target)

      // F 功能键在任何位置都有效
      if (/^F\d{1,2}$/.test(k) && !e.ctrlKey && !e.altKey && !e.metaKey) {
        let done = true
        switch (k) {
          case 'F1': S.openTrade('buy'); break
          case 'F2': S.openTrade('sell'); break
          case 'F3': S.openTrade('cancel'); break
          case 'F4': S.openTrade('funds'); break
          case 'F5':
            if (S.page === 'list') S.openStock(S.sym, 'min')
            else S.setChartMode(S.chartMode === 'min' || S.chartMode === 'min5' ? 'day' : 'min')
            break
          case 'F6': S.setBoard('watch'); break
          case 'F10': S.openStock(S.sym); S.setInfoTab('zhi'); break
          case 'F12': S.setTradeOpen(!S.tradeOpen); break
          default: done = false
        }
        if (done) { e.preventDefault(); (document.activeElement as HTMLElement | null)?.blur?.() }
        return
      }
      if (e.ctrlKey || e.metaKey || e.altKey) return

      if (k === 'Escape') {
        if (typing) { (e.target as HTMLElement).blur(); return }
        if (S.spriteSeed !== null) { S.closeSprite(); return }
        if (S.windows.length) {
          const top = S.windows.reduce((a, b) => (b.z > a.z ? b : a))
          S.closeWin(top.id)
          e.preventDefault()
          return
        }
        if (S.page === 'stock') {
          if (S.chartKeys.current?.('Escape')) return
          S.backToList()
        }
        return
      }
      if (typing) return

      // 键盘精灵
      if (/^[0-9a-zA-Z]$/.test(k)) {
        e.preventDefault()
        S.openSprite(k)
        return
      }

      if (k === 'Insert') { S.addWatch(S.sym); e.preventDefault(); return }
      if (k === 'Delete') { S.removeWatch(S.sym); e.preventDefault(); return }

      if (S.page === 'list') {
        const total = Math.max(0, S.table.total)
        const pageRows = Math.max(1, Math.floor((window.innerHeight - 52 - 22 - 26 - (S.tradeOpen ? 260 : 0) - 26) / rowHeight()) - 1)
        let n: number | null = null
        if (k === 'ArrowDown') n = S.selIndex + 1
        else if (k === 'ArrowUp') n = S.selIndex - 1
        else if (k === 'PageDown') n = S.selIndex + pageRows
        else if (k === 'PageUp') n = S.selIndex - pageRows
        else if (k === 'Home') n = 0
        else if (k === 'End') n = total - 1
        else if (k === 'Enter') {
          const r = S.table.row(S.selIndex)
          if (r) S.openStock(r.symbol)
          e.preventDefault()
          return
        }
        if (n !== null && total > 0) {
          e.preventDefault()
          S.setSelIndex(Math.max(0, Math.min(total - 1, n)))
        }
        return
      }

      // 个股页
      if (k === 'PageDown' || k === 'PageUp') { e.preventDefault(); S.stepStock(k === 'PageDown' ? 1 : -1); return }
      if (k === 'ArrowUp' || k === 'ArrowDown') {
        e.preventDefault()
        const isK = S.chartMode !== 'min' && S.chartMode !== 'min5'
        if (isK && S.chartKeys.current?.(k)) return
        S.stepStock(k === 'ArrowDown' ? 1 : -1)
        return
      }
      if (k === 'ArrowLeft' || k === 'ArrowRight') {
        if (S.chartKeys.current?.(k)) e.preventDefault()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
}

function Shell() {
  const s = useSim()
  const [classic, setClassic] = useState(() => localStorage.getItem('sim.layout') === 'classic')
  useEffect(() => {
    const layout = classic ? 'classic' : 'terminal'
    document.documentElement.dataset.layout = layout
    localStorage.setItem('sim.layout', layout)
    syncChartTheme()
  }, [classic])
  useHotkeys(s)
  useEffect(() => {
    document.title = s.page === 'stock' && s.quote ? `${s.quote.name} ${s.quote.code} - 模拟炒股` : '模拟炒股'
  }, [s.page, s.quote?.name])
  return (
    <div className="app" onContextMenu={(e) => { if (!isTyping(e.target)) e.preventDefault() }}>
      {classic ? <>
        <MenuBar modern={() => { setClassic(false); s.openStock(s.sym, 'day') }} />
        <Toolbar />
        <main className="main">{s.page === 'list' ? <QuoteTable /> : <StockPage />}</main>
        <TradePanel />
        <StatusBar />
      </> : <Terminal classic={() => { setClassic(true); s.backToList() }} />}
      <WinHost />
      <KeySprite />
      <ToastHost />
      <MsgBoxHost />
    </div>
  )
}

function BootScreen({ boot }: { boot: BootState }) {
  if (localStorage.getItem('sim.layout') !== 'classic') {
    return <main className="tr-boot"><section>
      <h1>模拟交易</h1>
      <progress aria-label="模拟引擎加载进度" value={boot.pct} max={100}/>
      {boot.error ? <><p role="alert">{boot.error}</p><button onClick={() => window.location.reload()}>重新加载</button></>
        : <p>{boot.stage}<span>{boot.pct}%</span></p>}
    </section></main>
  }
  return (
    <div className="boot">
      <div className="boot-box">
        <div className="win-tb"><span className="win-title">模拟炒股</span></div>
        <div className="boot-body">
          <div className="boot-t"><span className="mb-mark">模</span>正在启动模拟撮合引擎…</div>
          <div className="boot-bar"><i style={{ width: `${Math.max(5, boot.pct)}%` }} /></div>
          <div className="boot-s num"><span>{boot.error ? `加载异常：${boot.error}` : boot.stage}</span><span>{boot.pct}%</span></div>
          {boot.error && <button className="btn btn-def" onClick={() => window.location.reload()}>重新加载</button>}
        </div>
      </div>
    </div>
  )
}

export function App() {
  const [boot, setBoot] = useState<BootState>(() => workerBridge.bootState)
  useEffect(() => workerBridge.onBoot(setBoot), [])
  if (boot.staticMode && !boot.ready) return <BootScreen boot={boot} />
  return (
    <SimProvider>
      <Shell />
      {boot.saveError && <div className="save-error" role="alert" title={boot.saveError}>无法保存进度，请检查浏览器存储权限和剩余空间</div>}
    </SimProvider>
  )
}

export default App
