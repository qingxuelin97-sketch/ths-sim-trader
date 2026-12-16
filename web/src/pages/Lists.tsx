import { useMemo, useState } from 'react'
import { useSim } from '../store'
import { PageHead } from '../components/Chrome'
import { IconSearch } from '../components/Icons'
import { StockList } from '../components/StockList'
import type { Metric, SortState } from '../components/StockList'
import type { Nav } from './nav'

const BOARDS = [
  { k: 'all', t: '全部' },
  { k: 'sh', t: '沪市' },
  { k: 'sz', t: '深市' },
  { k: '创业板', t: '创业板' },
  { k: '科创板', t: '科创板' },
]

const RANKS: { k: string; t: string; m: Metric; sort: SortState }[] = [
  { k: 'up', t: '涨幅榜', m: 'pct', sort: { key: 'pct', dir: 'desc' } },
  { k: 'down', t: '跌幅榜', m: 'pct', sort: { key: 'pct', dir: 'asc' } },
  { k: 'speed', t: '快涨榜', m: 'speed5', sort: { key: 'speed5', dir: 'desc' } },
  { k: 'turn', t: '换手率', m: 'turnover', sort: { key: 'turnover', dir: 'desc' } },
  { k: 'amt', t: '成交额', m: 'amount', sort: { key: 'amount', dir: 'desc' } },
  { k: 'vr', t: '量比', m: 'vol_ratio', sort: { key: 'vol_ratio', dir: 'desc' } },
  { k: 'amp', t: '振幅', m: 'amplitude', sort: { key: 'amplitude', dir: 'desc' } },
]

/** 行情: 沪深京A 排行 */
export function MarketPage({ nav, active }: { nav: Nav; active: boolean }) {
  const { rows } = useSim()
  const [board, setBoard] = useState('all')
  const [rank, setRank] = useState('up')
  const R = RANKS.find((x) => x.k === rank)!
  const shown = useMemo(() => rows.filter((r) => {
    if (board === 'all') return true
    if (board === 'sh' || board === 'sz') return r.symbol.startsWith(board) && r.board_cn !== '创业板' && r.board_cn !== '科创板'
    return r.board_cn === board
  }), [rows, board])
  return (
    <div className="page">
      <PageHead className="tabs-hd" left={<span className="hd-tab on">沪深京A</span>}
        right={<button className="phd-ic" onClick={() => nav.openSearch()} aria-label="搜索"><IconSearch size={22} /></button>} />
      <div className="subbar">
        {BOARDS.map((b) => <span key={b.k} className={`chip ${board === b.k ? 'on' : ''}`} onClick={() => setBoard(b.k)}>{b.t}</span>)}
      </div>
      <div className="rankbar">
        {RANKS.map((x) => <span key={x.k} className={rank === x.k ? 'on' : ''} onClick={() => setRank(x.k)}>{x.t}</span>)}
      </div>
      <div className="page-body flush">
        <StockList rows={shown} nav={active} initialMetric={R.m} initialSort={R.sort}
          metrics={[R.m, ...(['pct', 'chg', 'amount', 'turnover'] as Metric[]).filter((m) => m !== R.m)]}
          onOpen={nav.openStock} />
      </div>
    </div>
  )
}

/** 自选 */
export function WatchPage({ nav, active }: { nav: Nav; active: boolean }) {
  const { rows, rowMap, watch, account } = useSim()
  const [tab, setTab] = useState<'watch' | 'hold'>('watch')
  const list = useMemo(() => {
    const syms = tab === 'watch' ? watch : (account?.positions ?? []).filter((p) => p.total > 0).map((p) => p.symbol)
    return syms.map((s) => rowMap.get(s)).filter((r): r is NonNullable<typeof r> => !!r)
  }, [tab, watch, account, rowMap, rows])
  return (
    <div className="page">
      <PageHead className="tabs-hd"
        left={<div className="hd-tabs">
          <span className={`hd-tab ${tab === 'watch' ? 'on' : ''}`} onClick={() => setTab('watch')}>自选股</span>
          <span className={`hd-tab ${tab === 'hold' ? 'on' : ''}`} onClick={() => setTab('hold')}>持仓股</span>
        </div>}
        right={<button className="phd-ic" onClick={() => nav.openSearch()} aria-label="搜索"><IconSearch size={22} /></button>} />
      <div className="page-body flush">
        <StockList rows={list} nav={active} onOpen={nav.openStock}
          empty={<div className="empty">{tab === 'watch' ? '还没有自选股，在个股页点击「+自选」即可添加' : '当前没有持仓'}</div>} />
      </div>
    </div>
  )
}
