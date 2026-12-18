import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { DerivativesDesk } from '../components/DerivativesDesk'
import { FundingDesk } from '../components/FundingDesk'
import { useSim, type WinId, type WinState } from '../store'
import { PortfolioView } from '../views/PortfolioView'
import { FundDesk, MarketMakerDesk, QuantDesk } from '../views/ProDeskView'
import { ReviewView } from '../views/ReviewView'
import { DiscloseWin } from '../windows/DiscloseWin'
import { HelpWin } from '../windows/HelpWin'
import { LhbWin } from '../windows/LhbWin'
import { LiveWin } from '../windows/LiveWin'
import { HunterWin, RadarWin } from '../windows/RadarWin'
import { AlgoWin } from '../windows/AlgoWin'
import { BoardWin } from '../windows/BoardWin'
import { AlertsWin } from '../windows/AlertsWin'
import { ResearchWin } from '../windows/ResearchWin'
import { TrainerWin } from '../windows/TrainerWin'
import { RoleCenter } from '../windows/RoleCenter'
import { SandboxWin } from '../windows/SandboxWin'
import { ShortLine } from '../windows/ShortLine'

interface WinDef { title: string; w: number; h: number; render: (tab: string | undefined, setTab: (t: string) => void) => ReactNode }

const DEFS: Record<WinId, WinDef> = {
  role: { title: '身份中心', w: 1180, h: 740, render: (t, set) => <RoleCenter tab={t} onTab={set} /> },
  deriv: { title: '衍生品 · 融资融券 · 大宗交易', w: 1040, h: 660, render: (t, set) => <DerivativesDesk tab={t} onTab={set} /> },
  funding: { title: '配资与资金压力', w: 1000, h: 640, render: () => <FundingDesk /> },
  fund: { title: '基金申赎', w: 1000, h: 640, render: () => <FundDesk /> },
  quant: { title: '量化策略', w: 1120, h: 720, render: () => <QuantDesk /> },
  mm: { title: '做市台', w: 920, h: 620, render: () => <MarketMakerDesk /> },
  review: { title: '智能助手', w: 1040, h: 680, render: (t, set) => <ReviewView tab={t} onTab={set} /> },
  portfolio: { title: '账户总览', w: 1140, h: 700, render: (t, set) => <PortfolioView tab={t} onTab={set} /> },
  shortline: { title: '短线精灵', w: 460, h: 560, render: () => <ShortLine /> },
  help: { title: '帮助', w: 640, h: 600, render: (t, set) => <HelpWin tab={t} onTab={set} /> },
  lhb: { title: '龙虎榜', w: 1180, h: 700, render: () => <LhbWin /> },
  disclose: { title: '权益披露 · 举牌 · 公告', w: 1060, h: 680, render: () => <DiscloseWin /> },
  live: { title: '实盘交易（真实五档 · 纸面成交）', w: 1060, h: 640, render: () => <LiveWin /> },
  sandbox: { title: '主力沙盒（上帝视角）', w: 1000, h: 640, render: () => <SandboxWin /> },
  algo: { title: '条件单与算法单', w: 1180, h: 720, render: () => <AlgoWin /> },
  board: { title: '董事会与考核', w: 1180, h: 780, render: (t) => <BoardWin tab={t} /> },
  radar: { title: '盘口雷达（公开盘口推断主力手法）', w: 1080, h: 640, render: () => <RadarWin /> },
  hunter: { title: '主力跟庄猎手（全市场公开信息扫描）', w: 1180, h: 680, render: () => <HunterWin /> },
  research: { title: '研究：选股 · 回测 · 配对 · 轮动', w: 1240, h: 800, render: (t, set) => <ResearchWin tab={t} onTab={set} /> },
  trainer: { title: 'K线盲练', w: 1180, h: 800, render: (t, set) => <TrainerWin tab={t} onTab={set} /> },
  alerts: { title: '预警', w: 1000, h: 620, render: () => <AlertsWin /> },
}

function WinFrame({ win, top }: { win: WinState; top: boolean }) {
  const { closeWin, focusWin, setWinTab } = useSim()
  const def = DEFS[win.id]
  const vw = window.innerWidth, vh = window.innerHeight
  const w = Math.min(def.w, vw - 40)
  const h = Math.min(def.h, vh - 90)
  const cascade = ((win.seq - 1) % 5) * 26
  const [pos, setPos] = useState(() => ({
    x: Math.max(8, Math.round((vw - w) / 2) + cascade - 52),
    y: Math.max(56, Math.round((vh - h) / 2) + cascade - 52),
  }))
  const drag = useRef<{ dx: number; dy: number } | null>(null)

  useEffect(() => {
    const move = (e: MouseEvent) => {
      const d = drag.current
      if (!d) return
      setPos({
        x: Math.max(-w + 120, Math.min(window.innerWidth - 120, e.clientX - d.dx)),
        y: Math.max(0, Math.min(window.innerHeight - 40, e.clientY - d.dy)),
      })
    }
    const up = () => { drag.current = null }
    window.addEventListener('mousemove', move)
    window.addEventListener('mouseup', up)
    return () => { window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up) }
  }, [w])

  return (
    <div
      className={`win ${top ? 'top' : ''}`}
      style={{ left: pos.x, top: pos.y, width: w, height: h, zIndex: 200 + win.z }}
      onMouseDown={() => focusWin(win.id)}
      role="dialog"
      aria-label={def.title}
      data-win={win.id}
    >
      <div
        className="win-tb"
        onMouseDown={(e) => {
          if ((e.target as HTMLElement).closest('button')) return
          drag.current = { dx: e.clientX - pos.x, dy: e.clientY - pos.y }
          e.preventDefault()
        }}
      >
        <span className="win-title">{def.title}</span>
        <button className="win-x" onClick={() => closeWin(win.id)} title="关闭 (Esc)">×</button>
      </div>
      <div className="win-body">{def.render(win.tab, (t) => setWinTab(win.id, t))}</div>
    </div>
  )
}

/** 功能窗口（身份中心 / 衍生品 / 配资 / 量化 / 做市 / 复盘 / 组合 / 短线精灵 / 帮助） */
export function WinHost() {
  const { windows } = useSim()
  if (!windows.length) return null
  const topZ = Math.max(...windows.map((w) => w.z))
  return <>{windows.map((w) => <WinFrame key={w.id} win={w} top={w.z === topZ} />)}</>
}
