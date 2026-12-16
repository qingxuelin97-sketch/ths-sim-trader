import { useEffect, useMemo, useRef, useState } from 'react'
import { boardTag, cls, fmt } from '../api'
import { useSim } from '../store'
import type { ListRow } from '../types'
import { IconSort } from './Icons'

export type Metric = 'pct' | 'chg' | 'amount' | 'turnover' | 'speed5' | 'vol_ratio' | 'amplitude' | 'volume'
export type SortKey = Metric | 'price'
export interface SortState { key: SortKey; dir: 'desc' | 'asc' }

export const METRIC_CN: Record<Metric, string> = {
  pct: '涨跌幅', chg: '涨跌额', amount: '成交额', turnover: '换手率', speed5: '涨速', vol_ratio: '量比', amplitude: '振幅', volume: '成交量',
}
const CYCLE: Metric[] = ['pct', 'chg', 'amount', 'turnover']

export const metricValue = (r: ListRow, k: SortKey): number => {
  switch (k) {
    case 'price': return r.price
    case 'pct': return r.pct
    case 'chg': return r.change
    case 'amount': return r.amount
    case 'turnover': return r.turnover
    case 'speed5': return r.speed5
    case 'vol_ratio': return r.vol_ratio
    case 'amplitude': return r.amplitude
    case 'volume': return r.volume
  }
}

export function sortRows(rows: ListRow[], s: SortState | null): ListRow[] {
  if (!s) return rows
  const sign = s.dir === 'desc' ? -1 : 1
  return rows.slice().sort((a, b) => {
    if (a.suspended !== b.suspended) return a.suspended ? 1 : -1
    return sign * (metricValue(a, s.key) - metricValue(b, s.key))
  })
}

export function MetricCell({ r, m }: { r: ListRow; m: Metric }) {
  const c = r.suspended ? 'flat' : cls(r.price, r.prev_close)
  if (r.suspended && (m === 'pct' || m === 'chg')) return <span className="pill flat">停牌</span>
  switch (m) {
    case 'pct': return <span className={`pill ${c}`}>{fmt.pct(r.pct)}</span>
    case 'chg': return <span className={`pill ${c}`}>{fmt.chg(r.change)}</span>
    case 'amount': return <span className="mv">{fmt.big(r.amount)}</span>
    case 'turnover': return <span className="mv">{fmt.pp(r.turnover)}</span>
    case 'speed5': return <span className={`mv ${cls(r.speed5, 0)}`}>{fmt.pct(r.speed5)}</span>
    case 'vol_ratio': return <span className="mv">{r.vol_ratio.toFixed(2)}</span>
    case 'amplitude': return <span className="mv">{fmt.pp(r.amplitude)}</span>
    case 'volume': return <span className="mv">{fmt.big(r.volume)}</span>
  }
}

function NameCell({ r }: { r: ListRow }) {
  const b = boardTag(r.board_cn, r.name)
  return (
    <div className="s-name">
      <div className="nm">{r.name}</div>
      <div className="cd num">{b && <i className={`bd bd-${b}`}>{b}</i>}{r.code}</div>
    </div>
  )
}

/** remembers the last price of every row and flashes changes */
function usePriceFlash(rows: ListRow[]) {
  const last = useRef(new Map<string, number>())
  const flash = new Map<string, string>()
  for (const r of rows) {
    const p = last.current.get(r.symbol)
    if (p !== undefined && p !== r.price) flash.set(r.symbol, r.price > p ? 'fl-up' : 'fl-down')
  }
  useEffect(() => { for (const r of rows) last.current.set(r.symbol, r.price) })
  return flash
}

export function StockList({ rows, metrics = CYCLE, initialMetric = 'pct', initialSort = null, sortable = true, nav = false, onOpen, empty }: {
  rows: ListRow[]
  metrics?: Metric[]
  initialMetric?: Metric
  initialSort?: SortState | null
  sortable?: boolean
  nav?: boolean
  onOpen: (sym: string) => void
  empty?: React.ReactNode
}) {
  const { sym, navOrder } = useSim()
  const [metric, setMetric] = useState<Metric>(initialMetric)
  const [sort, setSort] = useState<SortState | null>(initialSort)
  useEffect(() => setMetric(initialMetric), [initialMetric])
  useEffect(() => setSort(initialSort), [initialSort?.key, initialSort?.dir])
  const sorted = useMemo(() => sortRows(rows, sort), [rows, sort])
  const flash = usePriceFlash(rows)
  useEffect(() => { if (nav) navOrder.current = sorted.map((r) => r.symbol) })
  const activeRef = useRef<HTMLDivElement>(null)
  useEffect(() => { if (nav) activeRef.current?.scrollIntoView({ block: 'nearest' }) }, [sym, nav])

  const cycle = () => {
    const i = metrics.indexOf(metric)
    const next = metrics[(i + 1) % metrics.length]
    setMetric(next)
    if (sort && sort.key !== 'price') setSort({ key: next, dir: sort.dir })
  }
  const toggleSort = (key: SortKey) => {
    if (!sortable) return
    setSort((s) => (!s || s.key !== key ? { key, dir: 'desc' } : s.dir === 'desc' ? { key, dir: 'asc' } : null))
  }
  const dirOf = (key: SortKey) => (sort && sort.key === key ? sort.dir : null)

  return (
    <div className="slist">
      <div className="slist-hd">
        <span className="h-name">名称代码</span>
        <span className="h-price" onClick={() => toggleSort('price')}>最新{sortable && <IconSort dir={dirOf('price')} className="srt" />}</span>
        <span className="h-metric">
          <b onClick={cycle} title="切换显示指标">{METRIC_CN[metric]}<i className="cyc">⇋</i></b>
          {sortable && <span className="srt-hit" onClick={() => toggleSort(metric)}><IconSort dir={dirOf(metric)} className="srt" /></span>}
        </span>
      </div>
      {sorted.length === 0 && (empty ?? <div className="empty">暂无数据</div>)}
      {sorted.map((r) => {
        const c = r.suspended ? 'flat' : cls(r.price, r.prev_close)
        const fl = flash.get(r.symbol)
        return (
          <div key={r.symbol} ref={r.symbol === sym ? activeRef : undefined}
            className={`srow${r.symbol === sym ? ' sel' : ''}`} onClick={() => onOpen(r.symbol)}>
            <NameCell r={r} />
            <span className={`s-price num ${c}`}><span key={fl ? r.price : 'x'} className={fl ?? ''}>{fmt.p(r.price)}</span></span>
            <span className="s-metric num"><MetricCell r={r} m={metric} /></span>
          </div>
        )
      })}
    </div>
  )
}
