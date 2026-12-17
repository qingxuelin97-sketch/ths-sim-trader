import { useMemo, useState } from 'react'
import { boardTag, fmt, searchStocks, sgn } from '../api'
import { useSim } from '../store'

type BoardFilter = 'ALL' | 'WATCH' | 'POS' | 'MAIN' | 'GROWTH' | 'BSE' | 'ST' | 'US'

const FILTERS: { id: BoardFilter; label: string }[] = [
  { id: 'ALL', label: '全部' },
  { id: 'WATCH', label: '自选' },
  { id: 'POS', label: '持仓' },
  { id: 'MAIN', label: '沪深' },
  { id: 'GROWTH', label: '双创' },
  { id: 'BSE', label: '北证30' },
  { id: 'ST', label: 'ST' },
  { id: 'US', label: '美股T0' },
]

export function MarketSidebar({ onSelect }: { onSelect?: () => void }) {
  const { rows, sym, setSym, watch, toggleWatch, account, workbench } = useSim()
  const [filter, setFilter] = useState<BoardFilter>('ALL')
  const [kw, setKw] = useState('')

  const posSet = useMemo(() => new Set((account?.positions || []).filter((p) => p.total > 0).map((p) => p.symbol)), [account])
  const watchSet = useMemo(() => new Set(watch), [watch])

  const filtered = useMemo(() => {
    let list = rows
    if (filter === 'WATCH') list = list.filter((r) => watchSet.has(r.symbol))
    else if (filter === 'POS') list = list.filter((r) => posSet.has(r.symbol))
    else if (filter === 'MAIN') list = list.filter((r) => r.board === 'MAIN')
    else if (filter === 'GROWTH') list = list.filter((r) => r.board === 'CHINEXT' || r.board === 'STAR')
    else if (filter === 'BSE') list = list.filter((r) => r.board === 'BSE')
    else if (filter === 'ST') list = list.filter((r) => r.board === 'ST')
    else if (filter === 'US') list = list.filter((r) => r.board === 'US')
    if (kw.trim()) return searchStocks(list, kw, 40)
    return list
  }, [rows, filter, watchSet, posSet, kw])

  const netEq = workbench?.derivatives.net_equity ?? account?.equity ?? 0
  const initEq = account?.initial ?? netEq
  const pnl = netEq - initEq
  const pnlPct = initEq > 0 ? (pnl / initEq) * 100 : 0

  return (
    <aside className="col">
      <div className="radar-head">
        <div className="search-box">
          <span className="muted">⌕</span>
          <input
            value={kw}
            onChange={(e) => setKw(e.target.value)}
            placeholder="搜代码 / 名称 / 拼音 (如 NVDA, GZMT)"
          />
          {kw && <button className="muted" onClick={() => setKw('')}>✕</button>}
        </div>
        <div className="filter-pills">
          {FILTERS.map((f) => (
            <button key={f.id} className={`fpill ${filter === f.id ? 'on' : ''}`} onClick={() => setFilter(f.id)}>
              {f.label}
              {f.id === 'POS' && posSet.size > 0 ? `(${posSet.size})` : ''}
            </button>
          ))}
        </div>
      </div>

      <div className="radar-list">
        {filtered.map((r) => {
          const tag = boardTag(r.board_cn, r.name, r.board)
          const isFav = watchSet.has(r.symbol)
          const surv = r.surv_level ?? 0
          return (
            <div
              key={r.symbol}
              className={`srow ${r.symbol === sym ? 'active' : ''}`}
              onClick={() => { setSym(r.symbol); onSelect?.() }}
            >
              <button
                className={`srow-star ${isFav ? 'on' : ''}`}
                onClick={(e) => { e.stopPropagation(); toggleWatch(r.symbol) }}
                title={isFav ? '移出自选' : '加入自选'}
              >
                {isFav ? '★' : '☆'}
              </button>
              <div className="srow-main">
                <div className="srow-top">
                  <span className="srow-name">{r.name}</span>
                  {tag && <span className={`btag ${tag}`}>{tag}</span>}
                  {r.t0 && <span className="btag t0">T+0</span>}
                  {surv >= 2 && <span className="btag surv">Lv.{surv}</span>}
                </div>
                <div className="srow-sub num">
                  <span>{r.code}</span>
                  <span>·</span>
                  <span>{r.suspended ? '停牌核查' : r.sector}</span>
                </div>
              </div>
              <div className={`srow-px num ${sgn(r.pct)}`}>
                {r.currency === 'USD' ? '$' : ''}{fmt.p(r.price)}
              </div>
              <div className={`srow-pct num ${sgn(r.pct)}`}>
                {r.suspended ? '停牌' : fmt.pct(r.pct)}
              </div>
            </div>
          )
        })}
        {filtered.length === 0 && (
          <div style={{ padding: 24, textAlign: 'center' }} className="muted">当前筛选无标的</div>
        )}
      </div>

      <div className="acct-mini">
        <div className="acct-mini-item">
          <span className="lbl">账户净资产 (CNY)</span>
          <span className="val num">{fmt.big(netEq)}</span>
        </div>
        <div className="acct-mini-item">
          <span className="lbl">可用现金</span>
          <span className="val num">{fmt.big(account?.available)}</span>
        </div>
        <div className="acct-mini-item">
          <span className="lbl">累计盈亏</span>
          <span className={`val num ${sgn(pnl)}`}>{fmt.money(pnl)} ({fmt.pct(pnlPct)})</span>
        </div>
        <div className="acct-mini-item">
          <span className="lbl">组合净敞口</span>
          <span className="val num">{fmt.pp(workbench?.derivatives.net_exposure_pct ?? 0, 1)}</span>
        </div>
      </div>
    </aside>
  )
}
