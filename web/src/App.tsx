import { useEffect, useState } from 'react'
import { CenterWorkspace } from './components/CenterWorkspace'
import { DerivativesDesk } from './components/DerivativesDesk'
import { FundingDesk } from './components/FundingDesk'
import { GuidanceDesk } from './components/GuidanceDesk'
import { MarketSidebar } from './components/MarketSidebar'
import { RoleDesk } from './components/RoleDesk'
import { RoleHallModal, SearchModal, ToastOverlay } from './components/RoleHallModal'
import { TopBar } from './components/TopBar'
import { TradeDesk } from './components/TradeDesk'
import { SimProvider, useSim, type RightTab } from './store'
import { workerBridge, type BootState } from './workerClient'

function Workstation() {
  const { rightTab, setRightTab, workbench } = useSim()
  const [searchOpen, setSearchOpen] = useState(false)
  const [mobileCol, setMobileCol] = useState<'list' | 'chart' | 'wb'>('chart')

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setSearchOpen((v) => !v)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const breaches = workbench?.compliance.breach_count ?? 0
  const icHigh = (workbench?.funding.ic_pressure ?? 0) >= 65

  const RIGHT_TABS: { id: RightTab; label: string; dot?: boolean }[] = [
    { id: 'trade', label: '交易' },
    { id: 'role', label: '角色台', dot: breaches > 0 },
    { id: 'deriv', label: '工具箱' },
    { id: 'funding', label: '资金压', dot: icHigh },
    { id: 'guide', label: '引导' },
  ]

  return (
    <div className="app-shell">
      <TopBar onOpenSearch={() => setSearchOpen(true)} />

      <main className="workstation">
        <div className={`col ${mobileCol !== 'list' ? 'm-hide' : ''}`}>
          <MarketSidebar onSelect={() => setMobileCol('chart')} />
        </div>
        <div className={`col ${mobileCol !== 'chart' ? 'm-hide' : ''}`}>
          <CenterWorkspace />
        </div>
        <section className={`col ${mobileCol !== 'wb' ? 'm-hide' : ''}`}>
          <div className="wb-tabs">
            {RIGHT_TABS.map((t) => (
              <button key={t.id} className={`wb-tab ${rightTab === t.id ? 'on' : ''}`} onClick={() => setRightTab(t.id)}>
                {t.label}
                {t.dot && <span className="wb-dot" />}
              </button>
            ))}
          </div>
          <div className="wb-body">
            {rightTab === 'trade' && <TradeDesk />}
            {rightTab === 'role' && <RoleDesk />}
            {rightTab === 'deriv' && <DerivativesDesk />}
            {rightTab === 'funding' && <FundingDesk />}
            {rightTab === 'guide' && <GuidanceDesk />}
          </div>
        </section>
      </main>

      <nav className="mobile-nav">
        <button className={mobileCol === 'list' ? 'on' : ''} onClick={() => setMobileCol('list')}>全市场行情</button>
        <button className={mobileCol === 'chart' ? 'on' : ''} onClick={() => setMobileCol('chart')}>K线 · 十档</button>
        <button className={mobileCol === 'wb' ? 'on' : ''} onClick={() => setMobileCol('wb')}>下单 · 工作台</button>
      </nav>

      <RoleHallModal />
      <SearchModal open={searchOpen} onClose={() => setSearchOpen(false)} />
      <ToastOverlay />
    </div>
  )
}

function BootScreen({ boot }: { boot: BootState }) {
  return (
    <div className="boot-screen">
      <div className="boot-card">
        <div className="boot-title">
          <div className="brand-mark">QD</div>
          <span>QUANT·DESK v3 · 正在初始化全市场引擎</span>
        </div>
        <div className="boot-sub">
          浏览器本地 WebAssembly 运行真实多智能体撮合引擎：覆盖上证、深证、创业板、科创板、北交所 30cm、ST 及美股 T+0 实盘历史行情与 6 大主控身份体系。
        </div>
        <div className="boot-bar">
          <div className="boot-fill" style={{ width: `${Math.max(5, boot.pct)}%` }} />
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }} className="muted num">
          <span>{boot.error ? `加载异常：${boot.error}` : boot.stage}</span>
          <span>{boot.pct}%</span>
        </div>
        {boot.error && (
          <button className="btn-primary" onClick={() => window.location.reload()}>重新加载</button>
        )}
      </div>
    </div>
  )
}

export function App() {
  const [boot, setBoot] = useState<BootState>(() => workerBridge.bootState)

  useEffect(() => workerBridge.onBoot(setBoot), [])

  if (boot.staticMode && !boot.ready) {
    return <BootScreen boot={boot} />
  }

  return (
    <SimProvider>
      <Workstation />
    </SimProvider>
  )
}

export default App
