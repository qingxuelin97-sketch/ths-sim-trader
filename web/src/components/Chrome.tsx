import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { boardTag, cls, fmt, pinyinAbbr, searchStocks } from '../api'
import { useSim } from '../store'
import { IconBack, IconClose, IconSearch, IconTabHome, IconTabMarket, IconTabNews, IconTabTrade, IconTabWatch } from './Icons'

export type TabKey = 'home' | 'market' | 'watch' | 'trade' | 'news'

const TABS: { k: TabKey; t: string; I: (p: { size?: number }) => JSX.Element }[] = [
  { k: 'home', t: '首页', I: IconTabHome },
  { k: 'market', t: '行情', I: IconTabMarket },
  { k: 'watch', t: '自选', I: IconTabWatch },
  { k: 'trade', t: '交易', I: IconTabTrade },
  { k: 'news', t: '资讯', I: IconTabNews },
]

export function TabBar({ tab, onTab, without }: { tab: TabKey; onTab: (t: TabKey) => void; without?: TabKey[] }) {
  const { reg, orders } = useSim()
  const pending = orders.filter((o) => ['已报', '部成', '暂存'].includes(o.status)).length
  return (
    <nav className="tabbar">
      {TABS.filter((x) => !without?.includes(x.k)).map(({ k, t, I }) => (
        <button key={k} className={tab === k ? 'on' : ''} onClick={() => onTab(k)}>
          <span className="ti"><I size={23} />{k === 'trade' && (pending > 0 || (reg && reg.user.level >= 0)) && <i className="dot" />}</span>
          <span className="tt">{t}</span>
        </button>
      ))}
    </nav>
  )
}

/** Red app header */
export function PageHead({ title, sub, onBack, left, right, children, className }: {
  title?: ReactNode; sub?: ReactNode; onBack?: () => void; left?: ReactNode; right?: ReactNode; children?: ReactNode; className?: string
}) {
  return (
    <header className={`phd ${className ?? ''}`}>
      <div className="phd-bar">
        <div className="phd-l">{onBack ? <button className="phd-ic" onClick={onBack} aria-label="返回"><IconBack size={24} /></button> : left}</div>
        <div className="phd-c">{title && <div className="phd-t">{title}</div>}{sub && <div className="phd-s">{sub}</div>}</div>
        <div className="phd-r">{right}</div>
      </div>
      {children}
    </header>
  )
}

/** Search entry in the red header */
export function SearchPill({ onOpen, text = '代码 / 名称 / 拼音' }: { onOpen: () => void; text?: string }) {
  return (
    <button className="search-pill" onClick={onOpen}>
      <IconSearch size={15} /><span className="ph">{text}</span><span className="sp-btn">搜索</span>
    </button>
  )
}

export function Toasts() {
  const { toasts, dismiss } = useSim()
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast t-${t.kind}`} onClick={() => dismiss(t.id)}>
          <div className="tt">{t.title}</div>
          {t.text && <div className="tx">{t.text}</div>}
        </div>
      ))}
    </div>
  )
}

/** 键盘精灵: code / name / pinyin initials */
export function Spirit({ init, full, onPick, onClose }: { init: string; full: boolean; onPick: (sym: string) => void; onClose: () => void }) {
  const { rows } = useSim()
  const [kw, setKw] = useState(init)
  const [ix, setIx] = useState(0)
  const inp = useRef<HTMLInputElement>(null)
  const list = useMemo(() => searchStocks(rows, kw, 10), [rows, kw])
  useEffect(() => { inp.current?.focus() }, [])
  useEffect(() => setIx(0), [kw])
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') { e.preventDefault(); onClose() }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setIx((i) => Math.min(list.length - 1, i + 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setIx((i) => Math.max(0, i - 1)) }
    else if (e.key === 'Enter') { e.preventDefault(); const r = list[ix]; if (r) onPick(r.symbol) }
  }
  return (
    <div className={`spirit-mask ${full ? 'full' : ''}`} onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className="spirit" role="dialog" aria-label="键盘精灵">
        <div className="sp-hd">
          <div className="sp-box"><IconSearch size={16} />
            <input ref={inp} value={kw} onChange={(e) => setKw(e.target.value)} onKeyDown={onKey} placeholder="输入代码、名称或拼音首字母" />
            {kw && <button className="sp-x" onClick={() => setKw('')} aria-label="清除"><IconClose size={14} /></button>}
          </div>
          <button className="sp-cancel" onClick={onClose}>取消</button>
        </div>
        <div className="sp-title">{kw ? '搜索结果' : full ? '全部股票' : '键盘精灵 · 全部股票'}{!full && <span>↑↓ 选择　Enter 打开　Esc 关闭</span>}</div>
        <div className="sp-list">
          {list.length === 0 && <div className="empty">没有匹配的股票</div>}
          {list.map((r, i) => {
            const b = boardTag(r.board_cn, r.name)
            return (
              <div key={r.symbol} className={`sp-it ${i === ix ? 'on' : ''}`} onMouseEnter={() => setIx(i)} onClick={() => onPick(r.symbol)}>
                <span className="sp-code num">{r.code}</span>
                <span className="sp-name">{r.name}{b && <i className={`bd bd-${b}`}>{b}</i>}</span>
                <span className="sp-py">{pinyinAbbr(r.name)}</span>
                <span className={`sp-pct num ${cls(r.price, r.prev_close)}`}>{fmt.pct(r.pct)}</span>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}
