import { useEffect, useState } from 'react'
import { fmt } from './api'
import { IconMarkets, IconPortfolio, IconPro, IconReview, IconSearch, IconSettings, IconTrade } from './components/NavIcons'
import { RoleHallModal, SearchModal, ToastOverlay } from './components/RoleHallModal'
import { SimProvider, useSim, type PrimaryNav } from './store'
import { MarketView } from './views/MarketView'
import { PortfolioView } from './views/PortfolioView'
import { ProDeskView } from './views/ProDeskView'
import { ReviewView } from './views/ReviewView'
import { TradeView } from './views/TradeView'
import { workerBridge, type BootState } from './workerClient'

function Shell() {
  const {
    status, conn, account, workbench, nav, setNav, theme, setTheme, palette, setPalette,
    ctl, setRoleHallOpen,
  } = useSim()
  const [searchOpen, setSearchOpen] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)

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

  const heldCount = (account?.positions || []).filter((p) => p.total > 0).length
  const breaches = workbench?.compliance.breach_count ?? 0
  const netEq = workbench?.derivatives.net_equity ?? account?.equity ?? 0
  const role = workbench?.role
  const regime = status?.session_regime ?? 'OPEN_PRIME'
  const regimeCls = regime === 'MIDDAY_LULL' ? 'lull' : regime === 'CLOSE_FOCUS' ? 'focus' : 'prime'

  const NAV_ITEMS: { id: PrimaryNav; label: string; icon: React.ReactNode; badge?: number; danger?: boolean }[] = [
    { id: 'portfolio', label: '持仓', icon: <IconPortfolio />, badge: heldCount > 0 ? heldCount : undefined },
    { id: 'markets', label: '行情', icon: <IconMarkets /> },
    { id: 'trade', label: '交易', icon: <IconTrade /> },
    { id: 'pro', label: '专业台', icon: <IconPro />, badge: breaches > 0 ? breaches : undefined, danger: breaches > 0 },
    { id: 'review', label: '复盘', icon: <IconReview /> },
  ]

  return (
    <div className="shell" onClick={() => settingsOpen && setSettingsOpen(false)}>
      {/* LEFT: Ultra-Clean 5-Category Primary Navigation Rail */}
      <nav className="rail" aria-label="主导航">
        <div className="rail-logo" title="QUANT·DESK 全市场模拟终端">QD</div>
        {NAV_ITEMS.map((item) => (
          <button
            key={item.id}
            className={`rail-btn ${nav === item.id ? 'on' : ''}`}
            onClick={() => setNav(item.id)}
          >
            {item.icon}
            <span>{item.label}</span>
            {item.badge !== undefined && (
              <span className={`rail-badge num ${item.danger ? 'danger' : ''}`}>{item.badge}</span>
            )}
          </button>
        ))}
        <div className="rail-spacer" />
      </nav>

      {/* RIGHT: Minimal Top Header + Active Category Workspace */}
      <div className="main-col">
        <header className="header">
          <button className="hdr-search" onClick={() => setSearchOpen(true)}>
            <IconSearch />
            <span>搜索股票代码 / 简称 / 拼音…</span>
            <span className="hdr-kbd">⌘K</span>
          </button>

          <div className="hdr-clock">
            <span className={`live-dot ${conn ? '' : 'off'}`} />
            <span className="clock-main num">{status?.time || '09:15:00'}</span>
            <span className="clock-sub num">{status?.date || ''}</span>
            <span className={`regime-tag ${regimeCls}`}>
              {status?.session_regime_cn || status?.phase_cn || '盘前'}
            </span>
            <div className="play-grp">
              <button className={`pbtn ${status?.paused ? 'on' : ''}`} onClick={() => ctl(status?.paused ? 'resume' : 'pause')}>
                {status?.paused ? '▶' : '⏸'}
              </button>
              {[1, 5, 20].map((sp) => (
                <button key={sp} className={`pbtn num ${status?.speed === sp ? 'on' : ''}`} onClick={() => ctl('speed', sp)}>
                  {sp}×
                </button>
              ))}
              <button className="pbtn" onClick={() => ctl('run_to_close')} title="推进到收盘生成复盘">收盘</button>
              <button className="pbtn" onClick={() => ctl('next_day')} title="跳至下一交易日">次日</button>
            </div>
          </div>

          <div className="hdr-right" onClick={(e) => e.stopPropagation()}>
            <button className="equity-pill" onClick={() => setNav('portfolio')} title="点击查看我的全部资产与持仓明细">
              <span className="lbl">总资产</span>
              <span className="val num">¥{fmt.big(netEq)}</span>
            </button>

            <button className="role-chip" onClick={() => setRoleHallOpen(true)} title="点击切换 6 大主控身份与资金规模">
              <span className="role-dot" style={{ background: role?.accent || '#3b82f6' }} />
              <span className="role-chip-t">{role?.short || '主力/游资'}</span>
              <span className="role-chip-cap num">{role?.tier_info?.label || '100万'}</span>
            </button>

            <button className="icon-btn" onClick={() => setSettingsOpen((v) => !v)} title="主题与系统设置">
              <IconSettings />
            </button>

            {settingsOpen && (
              <div className="popover">
                <div className="pop-row">
                  <span className="pop-lbl">外观主题</span>
                  <div className="seg-2">
                    <button className={`neutral ${theme === 'obsidian' ? 'on' : ''}`} onClick={() => setTheme('obsidian')}>暗夜深邃</button>
                    <button className={`neutral ${theme === 'ivory' ? 'on' : ''}`} onClick={() => setTheme('ivory')}>清雅浅色</button>
                  </div>
                </div>
                <div className="pop-row">
                  <span className="pop-lbl">涨跌色标习惯</span>
                  <div className="seg-2">
                    <button className={`neutral ${palette === 'cn' ? 'on' : ''}`} onClick={() => setPalette('cn')}>红涨绿跌</button>
                    <button className={`neutral ${palette === 'us' ? 'on' : ''}`} onClick={() => setPalette('us')}>绿涨红跌</button>
                  </div>
                </div>
                <div className="pop-row" style={{ paddingTop: 6, borderTop: '1px solid var(--border)' }}>
                  <button
                    className="btn-sm danger"
                    onClick={() => {
                      setSettingsOpen(false)
                      if (window.confirm('确认清空当前模拟进度并重置账户？')) ctl('reset_account')
                    }}
                  >
                    重置模拟账户与进度
                  </button>
                </div>
              </div>
            )}
          </div>
        </header>

        <main className={`stage ${nav === 'trade' ? 'tight' : ''}`}>
          {nav === 'portfolio' && <PortfolioView />}
          {nav === 'markets' && <MarketView />}
          {nav === 'trade' && <TradeView onOpenSearch={() => setSearchOpen(true)} />}
          {nav === 'pro' && <ProDeskView />}
          {nav === 'review' && <ReviewView />}
        </main>
      </div>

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
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <div className="rail-logo" style={{ marginBottom: 0 }}>QD</div>
          <div>
            <div style={{ fontSize: 17, fontWeight: 800 }}>QUANT·DESK · 正在启动引擎</div>
            <div className="muted" style={{ fontSize: 12 }}>浏览器本地 WebAssembly 全市场撮合沙盘</div>
          </div>
        </div>
        <div className="boot-bar"><div className="boot-fill" style={{ width: `${Math.max(5, boot.pct)}%` }} /></div>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }} className="muted num">
          <span>{boot.error ? `加载异常：${boot.error}` : boot.stage}</span>
          <span>{boot.pct}%</span>
        </div>
        {boot.error && <button className="btn primary" onClick={() => window.location.reload()}>重新加载</button>}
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
    </SimProvider>
  )
}

export default App
